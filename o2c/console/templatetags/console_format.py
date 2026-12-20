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


def _draft_value(field, value):
    if value is None or value == "":
        return "Not set"
    if field in ("unit_price", "requested_price"):
        return usd(value)
    if field == "status":
        return readable(value)
    return str(value)


def _draft_changes(before, after, fields):
    changes = []
    for field, label in fields.items():
        old, new = before.get(field), after.get(field)
        if old == new:
            continue
        changes.append((label, _draft_value(field, old), _draft_value(field, new)))
    return changes


def _draft_issues(before, after, key):
    old, new = before.get(key) or [], after.get(key) or []
    return ([issue for issue in old if issue not in new], [issue for issue in new if issue not in old])


@register.inclusion_tag("console/draft_edit_event.html")
def draft_edit_event(detail):
    before, after = detail["before"], detail["after"]
    groups = []

    def add_group(label, old, new, fields, issue_key):
        changes = _draft_changes(old, new, fields)
        cleared, added = _draft_issues(old, new, issue_key)
        if changes or cleared or added:
            groups.append({"label": label, "changes": changes, "cleared": cleared, "added": added})

    add_group("Order details", before, after, {
        "customer": "Account", "ship_to": "Delivery location", "customer_po": "Customer PO",
        "requested_date": "Requested delivery date", "target_order": "Referenced order",
        "target_version": "Referenced order version", "status": "Status",
    }, "reasons")
    old_lines = {line["id"]: line for line in before.get("lines", [])}
    new_lines = {line["id"]: line for line in after.get("lines", [])}
    for number, key in enumerate(dict.fromkeys([*new_lines, *old_lines]), start=1):
        old, new = old_lines.get(key, {}), new_lines.get(key, {})
        label = f"Line {number}"
        sku = new.get("product_id") or old.get("product_id")
        if sku:
            label += f" · {sku}"
        add_group(label, old, new, {
            "product_id": "SKU", "quantity": "Quantity", "unit_price": "ERP unit price",
            "requested_price": "Proposed unit price",
        }, "issues")
    return {"detail": detail, "groups": groups, "status": after.get("status")}


@register.filter
def initials(value):
    words = str(value or "").split("@")[0].split()
    return "".join(word[0] for word in words[:2]).upper()


@register.filter
def mark_color(value):
    """A stable visual cue per sender, independent of status or row order."""
    return sum(map(ord, str(value))) % 6
