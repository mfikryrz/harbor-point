"""Case-scoped simulated correspondence. A reply is evidence, never an ERP command."""

import re

from django.db import transaction
from django.utils import timezone

from o2c.erp.models import Product, SalesOrder
from o2c.jobs.services import wake_after_commit
from .commands import EDITABLE, LedgerError, begin, can_simulate, ensure_editable, log_event, source_accounts
from .models import Clarification, Notification, Proposal


def recipient(p):
    if p.source_email_id and p.customer_id and p.source_email.sender.lower().endswith(".example"):
        if source_accounts(p) == {p.customer_id}:
            return p.source_email.sender
    return ""


def history(p):
    """Match original evidence to this account and site. Never copy an open order."""
    refs = [row["so"] for row in p.evidence.get("previous_orders", []) if row.get("so")]
    if not refs or not p.customer_id or not p.ship_to_id or not recipient(p):
        return []
    orders = (
        SalesOrder.objects.filter(
            pk__in=refs,
            customer_id=p.customer_id,
            ship_to_id=p.ship_to_id,
            order_date__lte=p.business_date,
        )
        .select_related("ship_to")
        .prefetch_related("lines__product")
        .order_by("-order_date", "-pk")
    )
    result = []
    for order in orders:
        order.items = list(order.lines.all())
        order.total = sum(row.qty_ordered * row.unit_price for row in order.items)
        order.reusable = order.status == "SHIPPED" and p.action == "create" and bool(order.items)
        result.append(order)
    return result


def comparison(orders):
    shipped = [o for o in orders if o.reusable]
    products = {row.product_id: row.product for o in shipped for row in o.items}
    rows = []
    for sku, product in products.items():
        counts = [sum(row.qty_ordered for row in o.items if row.product_id == sku) for o in shipped]
        rows.append({"product": product, "counts": counts, "different": len(set(counts)) > 1})
    return shipped, rows


def draft_question(p, shipped, rows):
    name = p.source_email.sender_name.split() or ["there"]
    date = p.requested_date.strftime(" for %A, %b %d") if p.requested_date else ""
    parts = [f"Hi {name[0]},", f"Could you confirm your order{date}?"]
    if shipped:
        common = [
            f"{r['counts'][0]} {r['product'].sell_uom} of {r['product'].name}"
            for r in rows
            if not r["different"]
        ]
        if common:
            parts.append(
                "Your previous orders included the following items.\n"
                + "\n".join("• " + line for line in common)
            )
        for r in rows:
            if r["different"]:
                options = [
                    f"{qty} {r['product'].sell_uom} as in {order.pk}" if qty else f"none as in {order.pk}"
                    for order, qty in zip(shipped, r["counts"])
                ]
                parts.append(
                    f"For {r['product'].name}, which quantity would you like? " + " or ".join(options) + "."
                )
        parts.append("Please confirm the order number to repeat and any changes.")
    elif p.action == "cancel":
        parts.append(f"Should we cancel {p.target_order_id or p.customer_po or 'your order'}?")
    elif any("attachment" in r for r in p.reasons):
        parts.append(
            f"We did not receive the attachment for {p.customer_po or 'your PO'}. "
            "Please paste each SKU and case or unit count into your reply."
        )
    elif p.action == "revise" or any("previous order" in r for r in p.reasons):
        parts.append("Please identify the order or PO to change, or confirm this is a new order.")
    elif any("date" in r for r in p.reasons):
        parts.append("Which delivery date should we use?")
    for i, item in enumerate(p.lines.all()):
        index = p.evidence.get("source_positions", {}).get(str(item.pk), i)
        sources = p.evidence.get("lines", [])
        source = sources[index] if index < len(sources) else {}
        if (
            item.quantity is None
            and source.get("requested_unit") == "box"
            and source.get("requested_quantity")
            and item.product_id
        ):
            parts.append(
                f"You mentioned {source.get('requested_quantity'):g} {'box' if source.get('requested_quantity') == 1 else 'boxes'} of {item.product.name}. "
                f"We sell {item.product.pack} per {item.product.sell_uom}. "
                "How many whole selling units did you want?"
            )
            continue
        if item.issues or item.quantity is None or not item.product_id:
            terms = f" ({item.product.sell_uom}, {item.product.pack})" if item.product_id else ""
            parts.append(f"Please confirm the SKU and whole selling units for {item.description}{terms}.")
        elif item.requested_price is not None and item.unit_price != item.requested_price:
            parts.append(
                f"Please confirm your requested price of ${item.requested_price} for {item.product_id}."
            )
    if len(parts) == 2:
        parts.append("Please confirm the products, quantities, and delivery instructions.")
    return "\n\n".join(parts + ["Thank you,\nHarbor Point Supply Co."])


def _text(raw):
    text = (raw or "").strip()
    if not text or len(text) > 3000 or "\x00" in text:
        raise LedgerError("invalid", "Enter a message of 1 to 3,000 characters.")
    return text


@transaction.atomic
def ask(pk, version, user, body):
    body = _text(body)
    cmd = begin(pk, version, user, "ask", body)
    p = cmd.proposal
    if cmd.replay:
        return p
    ensure_editable(p)
    address = recipient(p)
    if not address or p.action not in ("create", "revise", "cancel"):
        raise LedgerError("identity", "Verify a unique registered customer before requesting order details.")
    if p.questions.filter(closed_at=None).exists():
        raise LedgerError("conflict", "Finish the existing question before sending another.")
    notice = Notification.objects.create(
        case=p.case,
        proposal=p,
        recipient=address,
        body=body,
        subject=f"Re: {p.source_email.subject[:245]} · Request #{p.pk}",
        dedupe_key=f"clarify:{p.pk}:v{p.version}",
    )
    q = Clarification.objects.create(proposal=p, notice=notice, version=p.version + 1, customer=p.customer)
    if p.status == "price_review":
        p.status = "review"
    p.price_approved_version, p.price_approved_by = None, ""
    cmd.finish("clarification_requested", {"question": q.pk, "recipient": address, "message": body})
    wake_after_commit()
    return p


def _locked(qid):
    ref = Clarification.objects.get(pk=qid)
    p = Proposal.objects.select_for_update().get(pk=ref.proposal_id)
    q = Clarification.objects.select_for_update().get(pk=qid)
    return p, q


def current(p, q):
    return (
        p.version == q.version
        and p.status in EDITABLE
        and p.customer_id == q.customer_id
        and recipient(p) == q.notice.recipient
        and not q.closed_at
    )


@transaction.atomic
def receive(qid, user, body):
    if not can_simulate(user):
        raise LedgerError("forbidden", "Sign in to the simulator.")
    body = _text(body)
    p, q = _locked(qid)
    if q.notice.status != "delivered_simulated":
        raise LedgerError("conflict", "Wait for simulated delivery before replying.")
    if q.received_at:
        if q.reply == body:
            return p
        raise LedgerError("conflict", "This question already has a reply. Ask a follow-up in the case.")
    q.received_at, q.reply = timezone.now(), body
    active = current(p, q)
    if not active:
        q.closed_at, q.outcome = q.closed_at or timezone.now(), "Late reply · no changes"
    q.save()
    log_event(
        p.case,
        "customer_reply_received" if active else "late_reply_recorded",
        f"simulator:{user.get_username()}",
        {"question": q.pk, "sender": q.notice.recipient, "message": body},
        p,
    )
    if active:
        wake_after_commit()
    return p


def suggest(p, reply):
    """Accept only a complete, unambiguous reference or full SKU/quantity list."""
    unresolved = {"summary": "No single verified match. Review the reply or ask a follow-up."}
    text = re.sub(r"[\s.,!]+$", "", reply.casefold().strip())
    text = re.sub(r"^(?:yes|please|hi)[\s,!]+", "", text)
    text = re.sub(r"[\s,.]+(?:please|thanks|thank you)$", "", text)
    if p.action != "create":
        return unresolved
    shipped, rows = comparison(history(p))
    match = re.fullmatch(
        r"(?:(?:repeat|same as|use|reorder|like|confirm)\s+)?(so-[\w-]+)(?: for friday)?", text
    )
    if match and (not text.endswith(" for friday") or (p.requested_date and p.requested_date.weekday() == 4)):
        for order in shipped:
            if match[1].upper() == order.pk:
                return {
                    "order": order.pk,
                    "summary": f"Repeat {order.pk}. Review quantities and current prices.",
                }
    diff = [r for r in rows if r["different"]]
    if len(diff) == 1 and "napkin" in diff[0]["product"].name.lower():
        opt = re.fullmatch(
            r"(?:(?:same|the usual|usual order) )?(without|no|with|include)(?: (\d{1,4}) (?:cases?|cs) of)? (?:the |dinner )?napkins",
            text,
        )
        if opt:
            choices = [
                o
                for o, qty in zip(shipped, diff[0]["counts"])
                if (qty > 0) == (opt[1] in ("with", "include")) and (not opt[2] or qty == int(opt[2]))
            ]
            if len(choices) == 1:
                return {
                    "order": choices[0].pk,
                    "summary": f"The napkin selection matches {choices[0].pk}. Verify all lines.",
                }
    lines = []
    for part in re.split(r"\s*(?:,|;|\n|\band\b)\s*", text):
        match = re.fullmatch(
            r"(?:(hps-\d+)\s*[:x-]?\s*(\d{1,6})\s*(cs|cases?|ea|each)|(\d{1,6})\s*(cs|cases?|ea|each)\s+(?:of )?(hps-\d+))",
            part,
        )
        if not match or len(lines) >= 30:
            return unresolved
        sku, count, unit = (match[1] or match[6]).upper(), int(match[2] or match[4]), match[3] or match[5]
        uom = "CS" if unit.startswith("c") else "EA"
        if (
            not count
            or any(row["sku"] == sku for row in lines)
            or not Product.objects.filter(pk=sku, sell_uom=uom, status="ACTIVE").exists()
        ):
            return unresolved
        lines.append({"sku": sku, "quantity": count})
    return {
        "lines": lines,
        "summary": f"Matched {len(lines)} explicit SKU and selling-unit pairs. Check the draft.",
    }


@transaction.atomic
def analyze_reply(qid):
    p, q = _locked(qid)
    if q.closed_at or q.analyzed_at or not q.received_at:
        return
    if not current(p, q):
        q.closed_at, q.outcome = timezone.now(), "Draft changed · manual review"
        q.save()
        log_event(p.case, "reply_needs_manual_review", proposal=p, detail={"question": q.pk})
        return
    q.suggestion = suggest(p, q.reply)
    q.analyzed_at = timezone.now()
    q.save()
    log_event(
        p.case, "reply_checked", proposal=p, detail={"question": q.pk, "result": q.suggestion["summary"]}
    )


@transaction.atomic
def close(pk, version, user, question, note):
    note = _text(note)
    cmd = begin(pk, version, user, "close-question", [question, note])
    p = cmd.proposal
    if cmd.replay:
        return p
    ensure_editable(p)
    q = p.questions.select_for_update().filter(pk=question, closed_at=None).first()
    if not q:
        raise LedgerError("conflict", "This question is no longer open.")
    q.closed_at, q.outcome = timezone.now(), "Closed by operator"
    q.save()
    return cmd.finish("clarification_closed", {"question": q.pk, "operator_note": note})
