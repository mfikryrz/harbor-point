import json
from decimal import Decimal, InvalidOperation

from django import template
from django.core.serializers.json import DjangoJSONEncoder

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


@register.filter
def as_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder)
