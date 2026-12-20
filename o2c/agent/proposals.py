"""Convert model assertions into evidenced draft data, never unvalidated ERP writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import re
import unicodedata

from o2c.agent.catalog import SKU, concepts
from o2c.agent.dates import delivery_date
from o2c.agent.provider import business_text
from o2c.agent.grounding import VARIANTS
from o2c.agent.tools import check_availability, check_credit, conversion, order_summary
from o2c.workflow.services import LedgerError, effective_price

ORDER_ACTION = {
    "order": "create",
    "resend": "create",
    "revision": "revise",
    "cancellation": "cancel",
    "quote": "quote",
}
ROUTES = {
    "billing": "Send to accounts receivable to reconcile the customer's invoice.",
    "return": "Send to returns to verify the shipped goods and credit request.",
    "complaint": "Operations follow-up on service or delivery.",
    "onboarding": "Send to customer onboarding to establish an account and payment terms.",
    "automatic_reply": "Automatic reply archived.",
    "spam": "Unsolicited message archived.",
    "other": "Review the sender's request.",
}

CURRENCY = re.compile(r"(?:\$|\bUSD\s+)\s*(\d+(?:\.\d{1,2})?)", re.I)
RESENDING = re.compile(
    r"\b(?:resend(?:ing)?|re[ -]send(?:ing)?|sent (?:it |this )?again|sending (?:it |this )?again|duplicate copy)\b",
    re.I,
)
FORWARD_DIVIDER = re.compile(r"^\s*-{2,}\s*forwarded message\s*-{2,}\s*$", re.I | re.M)
NUMBER_WORDS = {
    s: i for i, s in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())
}
NUMBER_WORDS.update({"a": 1, "an": 1, "una": 1, "un": 1})
NUMBER = r"(?:\d+(?:\.\d+)?|" + "|".join(NUMBER_WORDS) + r")"
LINE_UNIT = re.compile(
    r"(?<![\w.#$-])(" + NUMBER + r")\s+(cs|cases?|boxes|box|cajas?|rolls?|rollos?|each|ea)\b",
    re.I,
)
UNIT_NAMES = {
    "cs": "case",
    "case": "case",
    "cases": "case",
    "box": "box",
    "boxes": "box",
    "caja": "caja",
    "cajas": "caja",
    "roll": "roll",
    "rolls": "roll",
    "rollo": "roll",
    "rollos": "roll",
    "each": "each",
    "ea": "each",
}


def fold(text):
    typography = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"})
    source = unicodedata.normalize("NFKC", str(text or "")).translate(typography)
    return " ".join(source.casefold().split())


def grounded(quote, text):
    return bool(quote and fold(quote) in fold(text))


def written_skus(text):
    return {item.upper().replace("–", "-").replace("—", "-") for item in SKU.findall(text)}


def verified_measure(item, explicit):
    """Bind the claimed count to an ordered unit or a conventional SKU row."""
    if item.quantity is None:
        return item.unit, ""
    qty = Decimal(str(item.quantity))
    source = re.split(r"\b(?:instead of|rather than)\b", fold(item.evidence), maxsplit=1)[0]
    pairs = set()
    for match in LINE_UNIT.finditer(source):
        if re.search(r"(?:\$|usd)\s*\d+(?:\.\d+)?\s*$", source[: match.start()]):
            continue  # 'at $30 a case' expresses price, not a second quantity of one.
        raw, unit = match.groups()
        value = Decimal(str(NUMBER_WORDS[raw])) if raw in NUMBER_WORDS else Decimal(raw)
        pairs.add((value, UNIT_NAMES[unit]))
    if len(pairs) == 1:
        count, unit = pairs.pop()
        if count != qty:
            return unit, "The stated quantity does not match the count attached to the unit in the source."
        if item.unit not in (unit, "unspecified"):
            return unit, "The proposed unit differs from the buyer's written unit."
        return unit, ""
    if pairs:
        return item.unit, "The quote contains multiple quantity and unit pairs; identify the intended line."
    if explicit:
        # Unitless SKU rows use ERP selling units. A pack size (e.g. 1000 ml)
        # or price is never accepted as the quantity merely because it is numeric.
        marker = re.search(
            r"(?:\bqty\.?\s*[:=]?|[,×x])\s*(\d+(?:\.\d+)?)\s*[.]?$",
            SKU.sub("", source),
            re.I,
        )
        if marker and Decimal(marker[1]) == qty:
            return "unspecified", ""
    return item.unit, "Confirm the quantity and selling unit from the buyer's original line."


@dataclass
class Line:
    product: object | None
    description: str
    quantity: int | None
    unit_price: Decimal | None
    requested_price: Decimal | None
    issues: list[str]
    details: dict


@dataclass
class Draft:
    request: object
    customer: object | None
    ship_to: object | None
    target: object | None
    action: str
    date: date | None
    po: str
    reasons: list[str] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    shortages: list[str] = field(default_factory=list)

    def fingerprint(self):
        if not self.customer or not self.lines or self.reasons or any(line.issues for line in self.lines):
            return None
        return {
            "customer": self.customer.pk,
            "ship_to": self.ship_to.pk if self.ship_to else None,
            "date": self.date.isoformat() if self.date else None,
            "po": fold(self.po),
            "lines": sorted(
                [
                    [line.product.pk, line.quantity, str(line.requested_price or "")]
                    for line in self.lines
                    if line.product
                ]
            ),
        }


def _line(item, tools, text, target, action):
    issues = []
    if not grounded(item.evidence, text):
        issues.append("Product evidence is missing from the original email.")
    codes = written_skus(item.evidence)
    if len(codes) > 1:
        issues.append("The product quote contains more than one SKU.")
    # Catalog IDs suggested by the model are never evidence of a buyer's SKU.
    # A short, single-product quote is sufficient for independent catalog lookup.
    explicit = next(iter(codes)) if len(codes) == 1 else None
    existing = {line.product_id: line for line in target.lines.all()} if target else {}
    query = item.description
    if explicit:
        query = SKU.sub("", item.evidence)
    elif len(concepts(item.evidence)) == 1:
        query = item.evidence
    # Shared noun in "N boxes of medium nitrile gloves and M boxes of small".
    # Match the exact clause, keeping the individual count separate from the product context.
    context = item.evidence
    for pair in VARIANTS.finditer(text):
        if pair[4].casefold() == item.evidence.casefold():
            query = f"{pair[6]} {pair[3]} gloves"
            context = pair[0]
            break
    match = tools.catalog.resolve(query, explicit, context, order_skus=existing.keys())
    if match.issue:
        issues.append(match.issue)
    p = match.product
    unit, measure_issue = verified_measure(item, explicit)
    if measure_issue:
        issues.append(measure_issue)
    qty, reason = conversion(item.quantity, unit, p, explicit)
    if measure_issue:
        qty = None
    if reason:
        issues.append(reason)
    old_line = existing.get(p.pk) if p else None
    if item.change in ("add", "subtract") and action == "revise" and qty is not None:
        original = old_line.qty_ordered if old_line else 0
        qty = original + (qty if item.change == "add" else -qty)
        if qty < 0:
            qty = None
            issues.append("Requested reduction exceeds the order quantity.")
    if qty == 0 and (action != "revise" or not old_line):
        issues.append("A new line requires a positive quantity.")
    raw_prices = sorted({Decimal(n) for n in CURRENCY.findall(item.evidence)})
    ask = None
    if len(raw_prices) == 1:
        if item.requested_unit_price is not None and raw_prices[0] == Decimal(str(item.requested_unit_price)):
            ask = raw_prices[0]
        else:
            issues.append("Verify the scope of the price quoted in the source.")
    elif item.requested_unit_price is not None or raw_prices:
        issues.append("Requested unit price cannot be verified from this line.")
    if ask is not None and (ask <= 0 or ask >= Decimal("100000000000000")):
        issues.append("Requested price is outside the supported currency range.")
        ask = None

    price = None
    availability = None
    if p:
        if tools.customer:
            try:
                price = effective_price(tools.customer.pk, p.pk, tools.email.business_date)
            except LedgerError as err:
                issues.append(str(err))
        else:
            price = p.list_price
        if old_line is not None and action == "revise":
            price = old_line.unit_price
        availability = check_availability(p)
        if availability is None:
            issues.append("Inventory could not be verified for this product.")
    details = {
        "source": item.evidence,
        **({"shared_context": context} if context != item.evidence else {}),
        "explicit_sku": explicit,
        "candidates": match.evidence(),
        "requested_quantity": item.quantity,
        "requested_unit": item.unit,
        "source_unit": unit if not measure_issue else None,
        "change": item.change,
        "availability": availability,
        "baseline_price": str(price) if price is not None else None,
        "model_suggested_sku": item.explicit_sku,
    }
    return Line(p, item.description[:500], qty, price, ask, issues, details)


def prepare(request, tools, full_text):
    email = tools.email
    action = ORDER_ACTION.get(request.intent, "route")
    target = (
        tools.target(request)
        if action in {"revise", "cancel"} or request.intent in {"billing", "return"}
        else None
    )
    address, address_issue = tools.verified_destination(request, full_text, target)
    po = request.customer_po or ""
    draft = Draft(request, tools.customer, address, target, action, None, po[:128])
    reasons = draft.reasons
    draft.details.update(
        {
            "summary": request.evidence,
            "quotes": [request.evidence],
            "intent": request.intent,
            "destination": request.destination,
            "registered_contact": bool(tools.contact),
            "possible_customers": tools.customer_candidates,
            "credit": check_credit(tools.customer),
        }
    )
    if target:
        draft.details["referenced_order"] = order_summary(target)
    history_requested = bool(
        re.search(
            r"\b(?:the usual|our usual|same as|last time|last order|previous order|earlier today|this morning|forgot|add to (?:our |the )?(?:prior |earlier |last )?order)\b",
            full_text,
            re.I,
        )
    )
    if history_requested:
        draft.details["previous_orders"] = [order_summary(o) for o in tools.past()]
    if action == "route":
        reasons.append(ROUTES.get(request.intent, ROUTES["other"]))
        return draft
    if not tools.customer:
        reasons.append("Verify the sender with a registered contact or onboard the new account.")
    if address_issue:
        reasons.append(address_issue)
    has_instruction = grounded(request.evidence, full_text)
    if not has_instruction and request.intent == "resend":
        # Models can omit the presentation-only forward separator while quoting
        # the original request. All other text and line evidence must still match.
        has_instruction = grounded(request.evidence, FORWARD_DIVIDER.sub("\n", full_text))
    if not has_instruction:
        reasons.append("The buyer's instruction needs source verification.")
    for ref in (request.customer_po, request.order_number):
        if ref and not grounded(ref, full_text):
            reasons.append("The order reference needs source verification.")
    draft.date, date_issue = delivery_date(request, full_text, email.business_date)
    if date_issue:
        reasons.append(date_issue)
    draft.details["date_resolution"] = {"model": request.requested_date, "verified": str(draft.date or "")}
    mentions_attachment = request.mentions_attachment or bool(
        re.search(
            r"\b(?:see (?:the )?attached|attached (?:purchase order|PO)|see (?:the )?attachment)\b",
            full_text,
            re.I,
        )
    )
    if mentions_attachment and not email.attachments:
        reasons.append("The referenced attachment is missing. Request the PO.")
    if history_requested and not target:
        reasons.append("Confirm the intended previous order and quantities.")
    if action in ("revise", "cancel") and not target:
        reasons.append("Confirm the single existing order to change.")
    if target and action in ("revise", "cancel"):
        if target.status != "OPEN":
            reasons.append(f"Order is {target.status}; verify remaining editable quantities.")
    if action == "cancel":
        reasons.append("Operator confirmation is required before cancelling an existing order.")
    if action != "cancel" and not request.items:
        reasons.append("Obtain the requested items and quantities.")
    if action == "create" and re.search(
        r"\b(?:not ordering|not an order|quote only|quote request)\b", full_text, re.I
    ):
        reasons.append("The source mentions a quote or explicitly disclaims ordering.")
    for item in request.items:
        line = _line(item, tools, full_text, target, action)
        draft.lines.append(line)
    if request.order_number and action == "create":
        reasons.append("Existing sales order reference on a new order; verify intent.")
    if target and action == "revise":
        old_skus = {line.product_id for line in target.lines.all()}
        if any(line.product and line.product.pk not in old_skus for line in draft.lines):
            reasons.append("A revision adds a new product line; verify the full change.")
    if len({str(line.product.pk) for line in draft.lines if line.product}) != sum(
        1 for line in draft.lines if line.product
    ):
        reasons.append("The same SKU appears on multiple lines. Verify quantities.")
    draft.details["lines"] = [line.details for line in draft.lines]
    return draft


def controls(drafts, email):
    """Cross-line checks prevent an omission by the interpreter from silently releasing an order."""
    full_text = email.subject + "\n" + business_text(email)
    transacting = [d for d in drafts if d.action in ("create", "revise")]
    if not transacting:
        return
    seen = {
        str(line.details["explicit_sku"]).upper()
        for d in transacting
        for line in d.lines
        if line.details["explicit_sku"]
    }
    remaining = written_skus(full_text) - seen
    if remaining:
        for d in transacting:
            d.reasons.append("Written SKU missing from proposed lines: " + ", ".join(sorted(remaining)) + ".")
    offered = {Decimal(price) for price in CURRENCY.findall(full_text)}
    seen_prices = {
        line.requested_price for d in transacting for line in d.lines if line.requested_price is not None
    }
    if offered - seen_prices or re.search(r"\d+(?:\.\d+)?\s*%", full_text):
        for d in transacting:
            d.reasons.append("Reconcile the customer's stated commercial terms before release.")
    for d in transacting:
        if d.request.intent == "resend":
            continue
        for line in d.lines:
            if not line.product or line.issues or not line.quantity or line.product.status != "ACTIVE":
                continue
            stock = line.details["availability"]
            needed = line.quantity
            if d.target:
                previous = next((p for p in d.target.lines.all() if p.product_id == line.product.pk), None)
                needed -= previous.qty_ordered if previous else 0
            if stock and needed > stock["available"]:
                incoming = ", ".join(f"{s['quantity']} due {s['expected']}" for s in stock["incoming"])
                d.shortages.append(
                    f"{line.product.pk}: {needed} additional {line.product.sell_uom} requested, "
                    f"{stock['available']} available." + (f" Inbound supply: {incoming}." if incoming else "")
                )
