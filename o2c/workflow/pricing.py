from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction

from o2c.erp.models import ContractPrice, CustomerPricePolicy, Product
from o2c.workflow.commands import LedgerError, begin, ensure_editable


def money(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount > Decimal("99999999999999.99"):
            raise ValueError
        if amount != amount.quantize(Decimal("0.01")):
            raise ValueError
        return amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError) as exc:
        raise LedgerError("invalid", "Enter a nonnegative USD amount with at most two decimal places.") from exc


def effective_price(customer_id, sku, on_date):
    if isinstance(on_date, str):
        on_date = date.fromisoformat(on_date)
    try:
        product = Product.objects.get(pk=sku)
    except Product.DoesNotExist as exc:
        raise LedgerError("invalid", "The product is not present in the ERP.") from exc
    prices = list(ContractPrice.objects.filter(
        customer_id=customer_id, product_id=sku, valid_from__lte=on_date, valid_to__gte=on_date,
    ).values_list("unit_price", flat=True)[:2])
    if len(prices) > 1:
        raise LedgerError("policy", "Multiple contract prices apply. Resolve the contract conflict first.")
    return prices[0] if prices else product.list_price


def reference_price(proposal, line):
    if proposal.action == "revise" and proposal.target_order_id and line.product_id:
        prices = list(proposal.target_order.lines.filter(product_id=line.product_id).values_list("unit_price", flat=True)[:2])
        if len(prices) > 1:
            raise LedgerError("policy", "Several existing lines use this SKU. Identify the intended line.")
        if prices:
            return prices[0]
    return effective_price(proposal.customer_id, line.product_id, proposal.business_date)


def price_bounds(proposal):
    policies = list(CustomerPricePolicy.objects.filter(
        customer_id=proposal.customer_id, valid_from__lte=proposal.business_date,
        valid_to__gte=proposal.business_date,
    )[:2])
    if len(policies) > 1:
        raise LedgerError("policy", "Several price delegations apply. Resolve the policy conflict first.")
    if policies:
        policy = policies[0]
        if not policy.reference.strip():
            raise LedgerError("policy", "A customer-specific delegation needs a documented reference.")
        return policy.max_line_percent, policy.max_order_discount, policy.reference
    return (
        Decimal(str(getattr(settings, "PRICE_AUTO_MAX_PERCENT", "10"))),
        Decimal(str(getattr(settings, "PRICE_AUTO_MAX_USD", "25"))),
        "standard-v1",
    )


def assess_price(proposal):
    if not proposal.customer_id:
        raise LedgerError("invalid", "Select the customer before requesting a price decision.")
    percent, total_limit, policy = price_bounds(proposal)
    total_discount = Decimal("0")
    needs_special = False
    changed = False
    differences = []
    for line in proposal.lines.select_related("product", "proposal").order_by("pk"):
        if not line.product_id or not line.quantity:
            raise LedgerError("invalid", "Resolve the product and selling-unit quantity on each line first.")
        reference = reference_price(proposal, line)
        if line.unit_price is not None and line.unit_price != reference:
            raise LedgerError("conflict", "The ERP reference price changed. Save a refreshed draft first.")
        price = line.requested_price
        if price is None or price == reference:
            continue
        if price < 0:
            raise LedgerError("invalid", "A requested price cannot be negative.")
        changed = True
        difference = reference - price
        if difference < 0 or difference * 100 > reference * percent:
            needs_special = True
        total_discount += max(Decimal("0"), difference) * line.quantity
        differences.append({"sku": line.product_id, "reference": str(reference), "requested": str(price),
                            "qty": line.quantity})
    if not changed:
        raise LedgerError("invalid", "No price exception was proposed on this order.")
    return {
        "eligible": not needs_special and total_discount <= total_limit, "policy": policy,
        "discount_usd": str(total_discount), "max_line_percent": str(percent),
        "max_order_discount": str(total_limit), "differences": differences,
    }


@transaction.atomic
def submit_price(proposal_id, version, user, note=""):
    cmd = begin(proposal_id, version, user, "submit_price", note)
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    ensure_editable(p)
    if p.action not in ("create", "revise"):
        raise LedgerError("policy", "Price exceptions apply to sales orders.")
    assessment = assess_price(p)
    from o2c.jobs.services import automation_enabled
    automatic = assessment["eligible"] and automation_enabled("price")
    p.status = "review" if automatic else "price_review"
    p.price_approved_version = p.version + 1 if automatic else None
    p.price_approved_by = f"policy:{assessment['policy']}" if automatic else ""
    return cmd.finish("price_approved_by_policy" if automatic else "price_review_requested",
                      {"assessment": assessment, "operator_note": note, "requested_by": cmd.actor,
                       "authorized_by": p.price_approved_by}, actor=p.price_approved_by or cmd.actor)


@transaction.atomic
def approve_price(proposal_id, version, user, note=""):
    cmd = begin(proposal_id, version, user, "approve_price", note, special_price=True)
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    if p.status != "price_review":
        raise LedgerError("policy", "Submit the price exception for review first.")
    if not note.strip():
        raise LedgerError("invalid", "Record the basis for the special price approval.")
    assessment = assess_price(p)
    p.price_approved_version = p.version + 1
    p.price_approved_by = cmd.actor
    p.status = "review"
    return cmd.finish("price_approved_by_operator", {"assessment": assessment, "operator_note": note})
