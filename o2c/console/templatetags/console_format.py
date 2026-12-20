from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()

STATUS_LABELS = {
    "draft": "Draft",
    "review": "Needs review",
    "price_review": "Price approval",
    "blocked": "Blocked",
    "released": "Released",
    "rejected": "Rejected",
    "reverted": "Reverted",
    "routed": "Routed",
    "pending": "Pending",
    "processed": "Processed",
    "delivered_simulated": "Delivered in simulation",
    "failed": "Delivery failed",
    "unknown": "Unconfirmed",
    "mixed": "In progress",
    "create": "New order",
    "revise": "Order revision",
    "cancel": "Cancellation",
    "quote": "Quotation",
    "route": "Service request",
    "billing": "Accounts receivable",
    "return": "Returns desk",
    "complaint": "Service and delivery complaints",
    "onboarding": "Customer onboarding",
    "automatic_reply": "Automatic reply archive",
    "spam": "Spam archive",
}


@register.filter
def readable(value):
    key = str(value or "")
    return STATUS_LABELS.get(key, key.replace("_", " ").capitalize() or "Unclassified")


@register.filter
def usd(value):
    if value is None or value == "":
        return "—"
    try:
        return f"${Decimal(str(value)):,.2f}"
    except (InvalidOperation, ValueError):
        return "—"


FIELD_LABELS = {
    "email_id": "Source email", "intent": "Request type", "model_intents": "Interpreted requests",
    "total_usd": "Order total (USD)", "customer_commitment": "Customer credit committed (USD)",
    "inventory_deltas": "Change in allocated stock", "requires_price_decision": "Price review required",
    "sku": "SKU", "qty": "Quantity", "ship_to": "Delivery location", "discount_usd": "Discount (USD)",
    "open_balance": "Open balance (USD)", "new_commitments": "New commitments (USD)",
    "limit": "Credit limit (USD)", "reserved_credit": "Credit reserved (USD)",
    "operator_note": "Operator’s note", "assessment": "Price assessment", "eligible": "Within delegated limits",
}
TRACE_FIELDS = {"request_fingerprint", "source_fingerprint", "prompt_version", "latency_ms",
                "usage", "calls", "tools", "source_digest"}


@register.inclusion_tag("console/detail_values.html")
def detail_values(value):
    if isinstance(value, dict):
        fields = [(FIELD_LABELS.get(k, k.replace("_", " ").capitalize() if k.islower() else k), v)
                  for k, v in value.items() if k not in TRACE_FIELDS and v not in (None, "", [], {})]
        return {"fields": fields}
    if isinstance(value, list):
        return {"items": value}
    if isinstance(value, bool):
        return {"value": "Yes" if value else "No"}
    if isinstance(value, str):
        value = STATUS_LABELS.get(value, value)
    return {"value": value}


@register.filter
def release_line_total(line):
    try:
        return Decimal(str(line["price"])) * Decimal(str(line["quantity"]))
    except (InvalidOperation, KeyError, TypeError):
        return None
