"""Persist interpreted requests and execute account-scoped, idempotent business tools."""

from __future__ import annotations

import re
from django.db import transaction

from o2c.agent.catalog import concepts
from o2c.agent.grounding import check_sources, without_phantom_cancel
from o2c.agent.proposals import RESENDING, controls, fold, prepare
from o2c.agent.provider import GroqProvider, business_text
from o2c.agent.routing import support_routes
from o2c.agent.tools import ERPTools, order_summary
from o2c.erp.models import Customer, SalesOrder
from o2c.workflow.models import Case, Email, Proposal, ProposalLine
from o2c.workflow.services import LedgerError, log_event, queue_shortage, release


def _resend_origin(drafts, email):
    sections = re.split(r"(?:-{2,}\s*)?forwarded message|^From:", email.body, flags=re.I | re.M, maxsplit=1)
    latest = sections[0]
    if not drafts or not RESENDING.search(email.subject + "\n" + latest):
        return None
    if any(not d.customer or not d.po or d.request.intent not in ("resend", "order") for d in drafts):
        return None
    if len(sections) > 1:
        # A validated old forwarded order may be identical even when the new
        # cover note changes its terms. Only a plain resend can link silently.
        cover = re.sub(re.escape(drafts[0].po), "", latest, flags=re.I)
        cover = re.sub(r"\b(?:no changes?|without (?:any )?changes?)\b", "", cover, flags=re.I)
        if concepts(cover) or re.search(
            r"\d|\b(?:except|instead|add|remove|omit|change\w*|adjust\w*|updated?|amend\w*|"
            r"cancel\w*|replace\w*|deliver\w*|ship\w*|discount\w*|price|quantity)\b",
            cover,
            re.I,
        ):
            return None
    keys = [d.fingerprint() for d in drafts]
    if any(key is None for key in keys):
        return None
    previous = Proposal.objects.filter(
        source_email__simulated_by=email.simulated_by,
        customer=drafts[0].customer,
        customer_po__iexact=drafts[0].po,
        source_email__sender__iexact=email.sender,
    ).select_related("case")
    cases = {p.case_id for p in previous}
    if len(cases) != 1:
        return None
    origin = previous.first().case
    old_keys = [p.evidence.get("source_fingerprint") for p in origin.proposals.all()]
    if len(old_keys) == len(keys) and all(keys.count(key) == old_keys.count(key) for key in keys):
        return origin
    return None


def _review_prior_order(draft, case, email):
    if draft.action != "create" or not draft.customer:
        return
    if draft.request.intent == "resend":
        draft.reasons.append("Could not verify an identical resend against one earlier case.")
    if not draft.po:
        return
    prior = Proposal.objects.filter(customer=draft.customer, customer_po__iexact=draft.po).exclude(case=case)
    if not email.simulated_by:
        prior = prior.exclude(source_email__simulated_by__gt="")
    sibling_orders = (
        case.proposals.filter(order__isnull=False).exclude(ship_to=draft.ship_to).values("order_id")
    )
    existing = SalesOrder.objects.filter(customer=draft.customer, customer_po__iexact=draft.po).exclude(
        pk__in=sibling_orders
    )
    if prior.exists() or existing.exists():
        draft.reasons.append(
            "An earlier proposal or sales order uses this PO. Verify whether this is a revision or duplicate."
        )
        draft.details["possible_cases"] = list(prior.values_list("case_id", flat=True).distinct()[:5])
        # A matched but materially changed PO is reviewable as an amendment.
        # The original order remains unchanged until an operator resolves intent.
        candidates = list(existing.filter(ship_to=draft.ship_to, status="OPEN").prefetch_related("lines")[:2])
        if len(candidates) == 1 and all(line.details["change"] == "set" for line in draft.lines):
            target = candidates[0]
            draft.action, draft.target = "revise", target
            draft.shortages.clear()  # On approval check the delta against existing reservations.
            draft.details["referenced_order"] = order_summary(target)
            old_prices = {line.product_id: line.unit_price for line in target.lines.all()}
            for line in draft.lines:
                if line.product and line.product.pk in old_prices:
                    line.unit_price = old_prices[line.product.pk]
                    line.details["baseline_price"] = str(line.unit_price)


def _destination_sections(text, tools, drafts):
    labels = []
    for marker in re.finditer(r"^([\w '()-]{2,55}):", text, re.M):
        address, issue = tools.destination(marker[1])
        if address and not issue:
            labels.append((address.pk, marker.start()))
    if len({pk for pk, _ in labels}) < 2:
        return
    located = {d.ship_to.pk for d in drafts if d.ship_to}
    expected = {pk for pk, _ in labels}
    for draft in drafts:
        if draft.action != "create":
            continue
        if expected - located:
            draft.reasons.append("Delivery list is incomplete; reconcile every named location.")
        elif draft.ship_to:
            start = next((i for i, (pk, _) in enumerate(labels) if pk == draft.ship_to.pk), None)
            if start is None:
                draft.reasons.append("This proposed destination does not appear in the delivery list.")
                continue
            section = text[labels[start][1] : labels[start + 1][1] if start + 1 < len(labels) else len(text)]
            if any(fold(line.details["source"]) not in fold(section) for line in draft.lines):
                draft.reasons.append(
                    "A product quote could not be verified against this destination's section."
                )


def _latest_exclusions(email, drafts):
    text = re.split(
        r"(?:-{2,}\s*)?forwarded message|^From:", business_text(email), flags=re.I | re.M, maxsplit=1
    )
    if len(text) < 2:
        return
    for clause in re.findall(r"\b(?:skip|omit|leave out)\s+(?:the\s+)?([^,.;!\n]+)", text[0], re.I):
        family = concepts(clause)
        for d in drafts:
            if len(family) != 1 or re.search(
                r"\b(?:don't|never|do not)\s+(?:skip|omit|leave out)", text[0], re.I
            ):
                d.reasons.append("Check the latest instruction against the forwarded list.")
                continue
            removed = [
                line
                for line in d.lines
                if concepts(line.description) == family
                and fold(clause).strip("s") in fold(line.description).strip("s")
            ]
            if removed:
                d.details.setdefault("excluded_by_latest_sender", []).extend(
                    line.details["source"] for line in removed
                )
                d.lines = [line for line in d.lines if line not in removed]
                d.details["lines"] = [line.details for line in d.lines]
                if not d.lines:
                    d.reasons.append("The latest message excludes all extracted lines.")


def save_proposal(case, email, draft):
    """Write this grounded draft and submit eligible actions to the shared ERP ledger."""
    fingerprint = draft.fingerprint()
    _review_prior_order(draft, case, email)
    price_change = any(
        line.requested_price is not None and line.requested_price != line.unit_price for line in draft.lines
    )
    issues = any(line.issues for line in draft.lines)
    status = "review" if draft.reasons or issues or price_change or email.simulated_by else "draft"
    if draft.action in ("route", "quote"):
        status = "routed" if draft.action == "route" or not (draft.reasons or issues) else "review"
    elif draft.shortages:
        status = "blocked"
        draft.reasons.extend(draft.shortages)
    if draft.customer and draft.customer.status == "CREDIT_HOLD" and draft.action in ("create", "revise"):
        status = "blocked"
        draft.reasons.append("The customer is on credit hold; release is blocked.")
    if draft.target and draft.target.status == "SHIPPED" and draft.action in ("revise", "cancel"):
        status = "blocked"
    if any(
        line.product and line.product.status == "DISCONTINUED" for line in draft.lines
    ) and draft.action in ("create", "revise"):
        status = "blocked"
    cancel_if_short = draft.shortages and re.search(
        r"\bif\b[^.\n]{0,85}\b(?:out of stock|not (?:in stock|available)|unavailable)\b[^.\n]{0,85}\bcancel\b",
        business_text(email),
        re.I,
    )
    if cancel_if_short:
        status = "rejected"
        draft.reasons.append("Customer explicitly requested cancellation if unavailable.")
    draft.details["source_fingerprint"] = fingerprint
    proposal = Proposal.objects.create(
        case=case,
        source_email=email,
        customer=draft.customer,
        ship_to=draft.ship_to,
        action=draft.action,
        status=status,
        customer_po=draft.po,
        target_order=draft.target,
        target_version=draft.target.version if draft.target else None,
        requested_date=draft.date,
        business_date=email.business_date,
        reasons=list(dict.fromkeys(draft.reasons)),
        evidence=draft.details,
    )
    ProposalLine.objects.bulk_create(
        [
            ProposalLine(
                proposal=proposal,
                product=line.product,
                description=line.description,
                quantity=line.quantity,
                unit_price=line.unit_price,
                requested_price=line.requested_price,
                issues=list(dict.fromkeys(line.issues)),
            )
            for line in draft.lines
        ]
    )
    log_event(
        case,
        "proposal_saved",
        proposal=proposal,
        detail={
            "intent": draft.request.intent,
            "status": status,
            "lines": len(draft.lines),
            "reasons": proposal.reasons,
            "requires_price_decision": price_change,
        },
    )
    if draft.shortages and draft.customer and draft.action in ("create", "revise"):
        ending = (
            "Your request was cancelled in accordance with your stock instruction."
            if cancel_if_short
            else "Your order has not been released. Our operations team is checking fulfillment options."
        )
        requested_date = f" Your requested date is {draft.date}." if draft.date else ""
        queue_shortage(
            proposal,
            email.sender,
            "We received your order request. " + " ".join(draft.shortages) + requested_date + " " + ending,
        )
    if status == "draft" and draft.action in ("create", "revise"):
        try:
            return release(proposal.pk, proposal.version)
        except LedgerError as err:
            proposal.status = "blocked" if err.code in ("credit", "stock", "policy") else "review"
            if err.code != "price":
                proposal.reasons = [*proposal.reasons, str(err)]
            proposal.save(update_fields=["status", "reasons", "updated_at"])
            log_event(case, "release_held", proposal=proposal, detail={"rule": err.code, "reason": str(err)})
            if err.code == "stock":
                queue_shortage(
                    proposal,
                    email.sender,
                    f"Your order has not been released: {err}. Our team is checking options.",
                )
    return proposal


def process_email(email_id, *, provider=None, model=None):
    """Run remote inference without a DB lock, and commit each entire email atomically."""
    email = Email.objects.select_related("case").get(pk=email_id)
    if email.status == "processed" and email.case_id:
        return email.case
    provider = provider or GroqProvider(model=model)
    initial = ERPTools(email)
    result = provider.interpret(email, initial.inspect)

    with transaction.atomic():
        email = Email.objects.select_for_update().get(pk=email_id)
        if email.status == "processed" and email.case_id:
            return email.case
        tools = ERPTools(email)
        if tools.customer:
            # Serialize PO matching and releases for the same account; a worker retry
            # may race another email from this buyer even though individual IDs differ.
            tools.customer = Customer.objects.select_for_update().get(pk=tools.customer.pk)
        full_text = email.subject + "\n" + business_text(email)
        requests, support_quotes = support_routes(result.interpretation.requests, tools)
        requests = without_phantom_cancel(requests, business_text(email))
        if sum(r.intent in ("order", "revision") for r in requests) == 1:
            requests = [check_sources(r, business_text(email)) for r in requests]
        drafts = [prepare(request, tools, full_text) for request in requests]
        for d in drafts:
            if d.action == "route" and d.request.intent in support_quotes:
                d.details["routing_evidence"] = {
                    "policy": "service-routing.1",
                    "quote": support_quotes[d.request.intent],
                }
        if not drafts:
            raise ValueError("The email has no disposition.")
        _destination_sections(full_text, tools, drafts)
        _latest_exclusions(email, drafts)
        controls(drafts, email)
        origin = _resend_origin(drafts, email)
        if origin:
            case = origin
            log_event(
                case,
                "linked_resend",
                detail={
                    "email_id": email.pk,
                    "reason": "Explicit resend of the same customer PO and requested content.",
                },
            )
        else:
            intent = " + ".join(dict.fromkeys(d.request.intent for d in drafts))
            case = Case.objects.create(title=email.subject[:300], intent=intent[:64])
        email.case = case
        email.status = "processed"
        email.save(update_fields=["case", "status"])
        audit = result.audit(email.pk)
        audit["model_intents"] = [r.intent for r in result.interpretation.requests]
        audit["interpreted_requests"] = [
            {
                "intent": request.intent,
                "destination": request.destination,
                "summary": request.evidence,
                "lines": [{"source": item.evidence} for item in request.items],
            }
            for request in requests
        ]
        if support_quotes:
            audit["source_routing"] = support_quotes
        log_event(case, "agent_interpretation", detail=audit)
        if not origin:
            for draft in drafts:
                save_proposal(case, email, draft)
        return case
