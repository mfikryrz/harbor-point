"""Presentation and prefill for account-verified orders and customer clarification."""

from decimal import Decimal
import re

from django.http import Http404

from o2c.erp.models import Product
from o2c.workflow import clarifications as chat
from o2c.workflow.models import Proposal, ProposalLine
from o2c.workflow.ledger import new_order_obstacles
from o2c.workflow.pricing import reference_price, LedgerError


def review_context(p):
    p.conversation = list(p.questions.select_related("notice").order_by("pk"))
    p.open_question = next((q for q in p.conversation if not q.closed_at), None)
    p.previous = chat.history(p)
    p.shipped, p.comparison = chat.comparison(p.previous)
    p.contact = ""
    if p.editable and p.action in ("create", "revise", "cancel"):
        p.obstacles = new_order_obstacles(p, p.display_lines, p.display_total)
        if p.obstacles:
            p.can_release = False
        p.contact = chat.recipient(p)
        if p.contact and (
            "previous_orders" in p.evidence or re.search(r"\balso (?:add|send)\b", p.source_email.body, re.I)
        ):
            p.earlier_drafts = (
                Proposal.objects.filter(
                    customer_id=p.customer_id,
                    ship_to_id=p.ship_to_id,
                    action="create",
                    source_email__sender__iexact=p.source_email.sender,
                    source_email__received_at__lt=p.source_email.received_at,
                    business_date=p.business_date,
                    status__in=("review", "price_review", "draft", "blocked"),
                )
                .exclude(case_id=p.case_id)
                .select_related("source_email")
                .order_by("-pk")[:3]
            )
        if p.contact and not p.open_question:
            p.question_text = chat.draft_question(p, p.shipped, p.comparison)
        if p.open_question:
            p.can_release = False
            p.next_step = (
                "Review the reply before updating the draft."
                if p.open_question.received_at
                else "Waiting for the buyer. Their reply will appear in this conversation."
            )
        elif not p.contact and p.evidence.get("verified_customer_id") != p.customer_id:
            p.next_step = "Verify the sender with a registered contact before sharing order details."
        elif p.customer_id and p.customer.status == "CREDIT_HOLD" and p.action == "create":
            p.can_release = False
            p.next_step = "Ask credit control to review the account hold before release."
        elif p.obstacles and not p.allow_receipt:
            p.next_step = "Resolve the ERP checks below before approving this order."
        elif p.status == "price_review":
            p.next_step = "A price approver must review this exception."
        elif p.can_release:
            p.next_step = "Review the final quantities and prices. Approval runs the ERP checks again."
        elif (
            p.has_prices
            and not p.price_approved_by
            and not p.reasons
            and not any(row.issues for row in p.display_lines)
        ):
            p.next_step = "Submit the price difference for a policy check."
        elif p.action in ("create", "revise") and not p.display_lines and not p.shipped:
            p.next_step = (
                "Request the missing items and quantities, then add the verified products in Edit draft."
            )
        elif p.shipped and not p.display_lines:
            p.next_step = "Compare the previous orders and confirm which items to repeat."
        elif p.allow_receipt:
            p.next_step = (
                "Review availability and the delivery deadline. Record verified receipts before retrying."
            )
        elif p.action == "cancel":
            p.next_step = "Check the target order and record your verification in Edit draft."
        else:
            p.next_step = "Verify the flagged details with the buyer, then update the draft."


def prefill(p, params, initial_lines):
    q = p.questions.filter(closed_at=None).first()
    if q and (not q.received_at or not chat.current(p, q) or str(q.pk) != params.get("reply")):
        raise LedgerError("conflict", "Review the open question in this case before editing.")
    if not q and params.get("reply"):
        raise LedgerError("conflict", "This customer reply is no longer current.")
    selected = params.get("from_order", "")
    if q:
        selected = q.suggestion.get("order", "")
    items = q.suggestion.get("lines", []) if q else []
    order = None
    if selected:
        order = next((o for o in chat.history(p) if o.reusable and o.pk == selected), None)
        if not order:
            raise Http404
        items = [{"sku": row.product_id, "quantity": row.qty_ordered} for row in order.items]
    changes, warnings = [], []
    products = Product.objects.select_related("inventory").in_bulk([row["sku"] for row in items])
    for item in items:
        product = products.get(item["sku"])
        if not product or product.status != "ACTIVE":
            warnings.append(f"{item['sku']} is unavailable. Confirm a substitute before adding this item.")
            continue
        existing = next((row for row in initial_lines if row["product"] == product.pk), None)
        old = existing["quantity"] if existing else None
        if existing and order:
            warnings.append(f"{product.pk} is already on the draft. Check the combined quantity.")
            continue
        if existing:
            existing["quantity"] = item["quantity"]
        else:
            initial_lines.append({"line_id": None, "product": product.pk, "quantity": item["quantity"]})
        price = reference_price(p, ProposalLine(product=product))
        stock = getattr(product, "inventory", None)
        changes.append(
            {
                "product": product,
                "before": old,
                "quantity": item["quantity"],
                "price": price,
                "available": stock.available if stock else None,
            }
        )
        if not stock or stock.available < item["quantity"]:
            warnings.append(f"Insufficient verified stock for {product.pk}.")
    remaining = None
    if p.customer_id:
        remaining = p.customer.credit_limit - p.customer.open_balance - p.customer.committed_credit
    total = sum((row["price"] * row["quantity"] for row in changes), Decimal("0"))
    if changes and remaining is not None and total > remaining:
        warnings.append("The selected items exceed the remaining customer credit.")
    return {
        "reply": q,
        "prior": order,
        "preview_changes": changes,
        "warnings": warnings,
        "remaining": remaining,
        "selection_total": total,
    }
