"""Public commands shared by the intake agent and the operator console."""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from o2c.erp.models import Address, Customer, Product, SalesOrder
from o2c.jobs.services import wake_after_commit
from o2c.workflow.commands import LedgerError, begin, can_operate, ensure_editable, log_event, source_accounts
from o2c.workflow.ledger import release, undo_revision
from o2c.workflow.models import Notification, ProposalLine
from o2c.workflow.receiving import record_receipt
from o2c.workflow.pricing import approve_price, effective_price, money, reference_price, submit_price

__all__ = [
    "LedgerError", "approve_price", "can_operate", "edit_draft", "effective_price", "log_event",
    "queue_shortage", "record_receipt", "reject", "release", "submit_price", "undo_revision",
]


def _optional(model, key, label):
    if key in (None, ""):
        return None
    result = model.objects.filter(pk=key).first()
    if result is None:
        raise LedgerError("invalid", f"The selected {label} does not exist.")
    return result


def _integer(value):
    if value in ("", None):
        return None
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n != n.to_integral_value() or n < 0 or n > 2147483647:
            raise ValueError
        return int(n)
    except (ValueError, InvalidOperation) as exc:
        raise LedgerError("invalid", "The selling-unit quantity must be a nonnegative whole number.") from exc


def _draft_state(p):
    return {
        "customer": p.customer_id, "ship_to": p.ship_to_id, "customer_po": p.customer_po,
        "requested_date": p.requested_date, "target_order": p.target_order_id, "target_version": p.target_version,
        "status": p.status, "reasons": p.reasons,
        "lines": list(p.lines.order_by("pk").values(
            "id", "product_id", "quantity", "unit_price", "requested_price", "issues",
        )),
    }


def _require_buyer_confirmation(confirmed, note, subject):
    if confirmed is not True or not note:
        raise LedgerError("confirmation", f"Record customer confirmation and supporting evidence for {subject}.")


def _edit_header(p, header, note):
    confirmed = header.get("customer_confirmed", False)
    if set(header) - {"customer_id", "ship_to_id", "customer_po", "requested_date", "target_order_id", "resolve_reasons", "customer_confirmed"}:
        raise LedgerError("invalid", "Unknown draft header field.")
    if "customer_id" in header and header["customer_id"] != p.customer_id:
        accounts = source_accounts(p)
        if accounts and header["customer_id"] not in accounts:
            raise LedgerError("identity", "Choose an account registered to the source sender.")
        if not note:
            raise LedgerError("invalid", "Record the basis for changing the customer.")
        p.customer = _optional(Customer, header["customer_id"], "customer")
        p.ship_to = None
        p.target_order = None
        p.target_version = None
        p.evidence = {**p.evidence, "verified_customer_id": None}
    if "ship_to_id" in header:
        if p.ship_to_id and header["ship_to_id"] != p.ship_to_id and not note:
            raise LedgerError("invalid", "Record evidence for the destination change.")
        p.ship_to = _optional(Address, header["ship_to_id"], "destination")
        if p.ship_to and p.ship_to.customer_id != p.customer_id:
            raise LedgerError("invalid", "The destination must belong to the customer.")
    if "customer_po" in header:
        new_po = (header["customer_po"] or "").strip()
        if p.customer_po and new_po.casefold() != p.customer_po.casefold():
            _require_buyer_confirmation(confirmed, note, "the changed PO reference")
        p.customer_po = new_po
        if len(p.customer_po) > 128:
            raise LedgerError("invalid", "The PO number is too long.")
    if "requested_date" in header:
        value = header["requested_date"]
        try:
            new_date = value if isinstance(value, date) else date.fromisoformat(value) if value else None
            if p.requested_date and new_date != p.requested_date:
                _require_buyer_confirmation(confirmed, note, "the delivery-date change")
            p.requested_date = new_date
        except (TypeError, ValueError) as exc:
            raise LedgerError("invalid", "Enter a valid delivery date.") from exc
    if "target_order_id" in header:
        if p.action not in ("revise", "cancel"):
            raise LedgerError("invalid", "Only revisions and cancellations have a target order.")
        target = _optional(SalesOrder, header["target_order_id"], "sales order")
        if target and target.customer_id != p.customer_id:
            raise LedgerError("invalid", "The target order belongs to a different customer.")
        if target and p.ship_to_id and target.ship_to_id != p.ship_to_id:
            raise LedgerError("invalid", "The target order belongs to a different destination.")
        if target and (p.target_order_id != target.pk or p.target_version != target.version) and not note:
            raise LedgerError("invalid", "Record why you selected the current sales order version.")
        p.target_order = target
        p.target_version = target.version if target else None
        if target:
            p.ship_to_id = target.ship_to_id
    if header.get("resolve_reasons") is True:
        if not note:
            raise LedgerError("invalid", "Record what was verified before clearing the review reasons.")
        p.evidence = {**p.evidence, "verified_customer_id": p.customer_id}
        p.reasons = []


def _edit_lines(p, changes, note, confirmed):
    # Keep the last resolved SKU even across an intermediate save with a blank product.
    # An operator may correct an unresolved match without silently substituting a resolved item.
    product_basis = dict(p.evidence.get("verified_line_products", {}))
    rows = {line.pk: line for line in p.lines.select_for_update().order_by("pk")}
    # The intake tool persists its source evidence and proposal lines in the same order.
    # An explicit buyer SKU is still evidence when its description prevented an initial match.
    sources = p.evidence.get("lines", [])
    positions = p.evidence.get("source_positions", {str(key): i for i, key in enumerate(rows)})
    for row in rows.values():
        index = positions.get(str(row.pk))
        source = sources[index] if index is not None and index < len(sources) else {}
        product_basis.setdefault(str(row.pk), row.product_id or source.get("explicit_sku"))
    seen = set()
    for patch in changes:
        if set(patch) - {"id", "product_id", "quantity", "requested_price", "resolve_issues", "remove"}:
            raise LedgerError("invalid", "Unknown draft line field.")
        if patch.get("id") is None:
            if p.action not in ("create", "revise") or patch.get("remove"):
                raise LedgerError("invalid", "Only order drafts can receive new items.")
            _require_buyer_confirmation(confirmed, note, "adding products")
            qty = _integer(patch.get("quantity"))
            product = _optional(Product, patch.get("product_id"), "product")
            if not product or product.status != "ACTIVE" or not qty:
                raise LedgerError("invalid", "Add an active product and a positive selling-unit quantity.")
            price = patch.get("requested_price")
            line = ProposalLine.objects.create(
                proposal=p, product=product, quantity=qty, description=product.name,
                requested_price=money(price) if price not in ("", None) else None,
            )
            rows[line.pk] = line
            product_basis[str(line.pk)] = product.pk
            seen.add(line.pk)
            continue
        try:
            line = rows[int(patch["id"])]
        except (TypeError, ValueError, KeyError) as exc:
            raise LedgerError("invalid", "One of the requested lines does not belong to this draft.") from exc
        if line.pk in seen:
            raise LedgerError("invalid", "Each draft line may be edited once in a command.")
        seen.add(line.pk)
        if patch.get("remove"):
            _require_buyer_confirmation(confirmed, note, "removing a draft line")
            rows.pop(line.pk)
            line.delete()
            continue
        if "product_id" in patch:
            basis = product_basis.get(str(line.pk)) or line.product_id
            product = _optional(Product, patch["product_id"], "product")
            if product and basis and product.pk != basis:
                _require_buyer_confirmation(confirmed, note, "the product substitution")
            product_basis[str(line.pk)] = product.pk if product else basis
            line.product = product
        if "quantity" in patch:
            line.quantity = _integer(patch["quantity"])
        if "requested_price" in patch:
            value = patch["requested_price"]
            proposed = money(value) if value not in (None, "") else None
            if proposed != line.requested_price:
                if not note:
                    raise LedgerError("invalid", "Record the supporting evidence for this price change.")
                baseline = reference_price(p, line) if p.customer_id and line.product_id else None
                previous = line.requested_price if line.requested_price is not None else line.unit_price
                next_price = proposed if proposed is not None else baseline
                if previous is not None and (next_price is None or next_price > previous):
                    _require_buyer_confirmation(confirmed, note, "the buyer's higher or unresolved price")
            line.requested_price = proposed
        if patch.get("resolve_issues"):
            if not note:
                raise LedgerError("invalid", "Record what was verified before clearing line issues.")
            line.issues = []
    p.evidence = {**p.evidence, "verified_line_products": product_basis, "source_positions": positions}
    if p.action in ("create", "revise") and not rows and not p.reasons:
        raise LedgerError("invalid", "Add the confirmed items before clearing all order issues.")
    if any(x.get("id") is None for x in changes):
        products = [row.product_id for row in rows.values() if row.product_id]
        if len(products) != len(set(products)):
            raise LedgerError("invalid", "Combine duplicate products into one confirmed quantity.")
    # Header changes (customer/target order) can change every line's reference price.
    for line in rows.values():
        line.unit_price = reference_price(p, line) if p.customer_id and line.product_id else None
        line.save()


@transaction.atomic
def edit_draft(proposal_id, version, user, *, header=None, lines=None, note="", reply_id=None, from_order=""):
    header = header or {}
    lines = lines or []
    note = note.strip()
    cmd = begin(proposal_id, version, user, "edit", [header, lines, note, reply_id, from_order])
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    ensure_editable(p)
    from .clarifications import current, history
    q = p.questions.select_for_update().filter(closed_at=None).first()
    if q or reply_id:
        if not q or q.pk != reply_id or not q.received_at or not current(p, q) or not note:
            raise LedgerError("conflict", "Review the latest customer reply or close the open question first.")
        if header.get("customer_id", p.customer_id) != q.customer_id:
            raise LedgerError("identity", "The customer must match the reply.")
        q.closed_at, q.outcome = timezone.now(), "Reviewed in draft"
        q.save()
    if from_order:
        if (not any(o.reusable and o.pk == from_order for o in history(p))
                or header.get("customer_id", p.customer_id) != p.customer_id
                or header.get("ship_to_id", p.ship_to_id) != p.ship_to_id):
            raise LedgerError("invalid", "The referenced order cannot be reused at this destination.")
        _require_buyer_confirmation(header.get("customer_confirmed"), note, "a repeat order")
    if (reply_id or from_order) and lines and not any(not c.get("remove") for c in lines):
        raise LedgerError("invalid", "Include at least one confirmed product.")
    before = _draft_state(p)
    _edit_header(p, header, note)
    _edit_lines(p, lines, note, header.get("customer_confirmed", False))
    p.price_approved_version = None
    p.price_approved_by = ""
    # An operator's partially edited draft is never auto-released in the background.
    p.status = "review"
    return cmd.finish("draft_edited", {"before": before, "after": _draft_state(p), "operator_note": note,
                                     "reply_id": reply_id, "from_order": from_order,
                                     "customer_confirmed": header.get("customer_confirmed") is True})


@transaction.atomic
def reject(proposal_id, version, user, note=""):
    cmd = begin(proposal_id, version, user, "reject", note)
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    ensure_editable(p)
    p.status = "rejected"
    p.questions.filter(closed_at=None).update(closed_at=timezone.now(), outcome="Proposal rejected")
    p.price_approved_version = None
    p.price_approved_by = ""
    result = cmd.finish("proposal_rejected", {"operator_note": note})
    prior = p.notifications.filter(dedupe_key__startswith="shortage:").order_by("pk").first()
    if prior:
        final, created = Notification.objects.get_or_create(
            dedupe_key=f"shortage-declined:{p.pk}", defaults={
                "case": p.case, "proposal": p, "recipient": prior.recipient,
                "subject": "Update on your requested order",
                "body": "Our operations team reviewed your request. We could not fulfill this order as requested. "
                        "The order has been declined and no stock has been allocated.",
            },
        )
        if created:
            log_event(p.case, "final_shortage_notice_queued", cmd.actor, {"notification": final.pk}, p)
            wake_after_commit()
    return result


@transaction.atomic
def queue_shortage(proposal, recipient, body):
    """Persist the verified customer's message and its deduplication key in the same transaction."""
    if not recipient or not body.strip():
        raise LedgerError("invalid", "A shortage notification needs a recipient and message.")
    notification, created = Notification.objects.get_or_create(
        dedupe_key=f"shortage:{proposal.pk}:v{proposal.version}", defaults={
            "case": proposal.case, "proposal": proposal, "recipient": recipient,
            "subject": "Stock availability for your order", "body": body, "status": "pending",
        },
    )
    if created:
        log_event(proposal.case, "shortage_notification_queued", proposal=proposal,
                  detail={"notification": notification.pk, "recipient": recipient, "destination": "simulation"})
        wake_after_commit()
    return notification
