from django.db import transaction

from o2c.erp.models import Inventory
from o2c.workflow.commands import LedgerError, can_operate, ensure_editable, log_event
from o2c.workflow.models import Proposal, VerifiedReceipt


@transaction.atomic
def record_receipt(proposal_id, user, *, reference, sku, quantity, note):
    """Record actual received units. A supplier promise is insufficient."""
    if not can_operate(user):
        raise LedgerError("forbidden", "A verified stock receipt requires an authenticated operator.")
    reference = str(reference or "").strip().upper()
    sku = str(sku or "").strip().upper()
    note = str(note or "").strip()
    if not reference or len(reference) > 128 or not note or len(note) > 2000:
        raise LedgerError("invalid", "Provide a unique receipt-line reference and a verification note.")
    text = str(quantity)
    if len(text) > 10 or isinstance(quantity, bool) or not text.isascii() or not text.isdigit():
        raise LedgerError("invalid", "Provide a positive whole selling-unit quantity.")
    quantity = int(quantity)
    if not 1 <= quantity <= 2147483647:
        raise LedgerError("invalid", "Receipt quantity is outside inventory limits.")
    try:
        p = Proposal.objects.select_for_update().get(pk=proposal_id)
    except Proposal.DoesNotExist as exc:
        raise LedgerError("invalid", "The referenced proposal does not exist.") from exc

    def verify_replay(existing):
        if (existing.proposal_id, existing.product_id, existing.quantity) != (p.pk, sku, quantity):
            raise LedgerError("conflict", "This receipt reference is already recorded with different details.")
        return existing

    existing = VerifiedReceipt.objects.filter(pk=reference).first()
    if existing:
        return verify_replay(existing)
    ensure_editable(p)
    if p.action not in ("create", "revise") or not p.lines.filter(product_id=sku).exists():
        raise LedgerError("invalid", "Choose a requested product on an open proposal.")
    try:
        stock = Inventory.objects.select_for_update().get(product_id=sku)
    except Inventory.DoesNotExist as exc:
        raise LedgerError("unavailable", "The ERP stock record is missing.") from exc
    new_on_hand = stock.on_hand + quantity
    if new_on_hand > 2147483647:
        raise LedgerError("invalid", "Receipt exceeds the inventory quantity limit.")
    receipt, created = VerifiedReceipt.objects.get_or_create(
        reference=reference, defaults={"proposal": p, "product_id": sku, "quantity": quantity,
                                      "actor": user.get_username(), "note": note,
                                      "on_hand_before": stock.on_hand, "on_hand_after": new_on_hand},
    )
    if not created:
        return verify_replay(receipt)
    stock.on_hand = new_on_hand
    stock.save(update_fields=["on_hand"])
    log_event(p.case, "stock_receipt_verified", actor=f"operator:{receipt.actor}", proposal=p, detail={
        "reference": reference, "sku": sku, "quantity": quantity, "before": receipt.on_hand_before,
        "after": receipt.on_hand_after, "verification": note,
    }, command_key=f"receipt:{reference}")
    return receipt
