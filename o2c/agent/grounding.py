"""Conservative source checks for omitted variants, commercial terms and reorders."""

import re

from .schema import Item

REPEAT = re.compile(r"\b(?:same as (?:the )?last time|(?:our|the) usual (?:takeout )?order)\b", re.I)
VARIANTS = re.compile(
    r"\b(\d+) boxes of (medium|large|small) (nitrile|vinyl) gloves\s+and\s+"
    r"((\d+) boxes of (medium|large|small))(?=[?.,!\n]|$)",
    re.I,
)
PRICE = r"\s+at (?:our contract price of )?\$(\d+(?:\.\d{1,2})?)(?=\s|/|[,!.]|$)"


def price_excerpt(source, text):
    if source and len(source) < 501 and text.casefold().count(source.casefold()) == 1:
        match = re.search(re.escape(source) + PRICE, text, re.I)
        if match:
            return match.group(0), match[1]
    return None


def extra_variant(body, sources):
    match = VARIANTS.search(body)
    if not match or any(
        match[4].casefold() in s.casefold() and match[2].casefold() not in s.casefold() for s in sources
    ):
        return None
    if not any(match[2].casefold() in s.casefold() and "gloves" in s.casefold() for s in sources):
        return None
    return Item(
        description=f"{match[6]} {match[3]} gloves",
        explicit_sku=None,
        quantity=int(match[5]),
        unit="box",
        requested_unit_price=None,
        change="add",
        evidence=match[4],
    )


def check_sources(request, body):
    if request.intent not in ("order", "revision"):
        return request
    updates = {}
    if REPEAT.search(body) and not re.search(r"\b(?:amend|revise|change|modify|cancel|update)\b", body, re.I):
        updates.update(intent="order", evidence=body[:500])
    items = []
    for item in request.items:
        if (
            item.quantity is None
            and item.unit == "box"
            and item.evidence in body
            and re.fullmatch(r"(?:a|one) box of [\w -]+", item.evidence.strip(), re.I)
        ):
            # Preserve the buyer's count. Packaging still goes through ERP conversion.
            item = item.model_copy(update={"quantity": 1.0})
        if updates and not re.search(
            r"\b\d+\b|\b(?:an?|one) (?:box|case|roll)\b|\bHPS-\d+", item.evidence, re.I
        ):
            if item.quantity is not None or item.explicit_sku:
                continue
        extended = price_excerpt(item.evidence, body)
        if extended and item.requested_unit_price in (None, float(extended[1])):
            item = item.model_copy(
                update={"evidence": extended[0], "requested_unit_price": float(extended[1])}
            )
        items.append(item)
    extra = extra_variant(body, [i.evidence for i in items])
    if extra and len(items) == 1:
        items.append(extra)
        updates["evidence"] = body[:500]
    return request.model_copy(update={**updates, "items": items})


def without_phantom_cancel(requests, body):
    """An exclusion from a forwarded shopping list is not an order cancellation."""
    cover = re.split(r"(?:-{2,}\s*)?forwarded message|^From:", body, flags=re.I | re.M, maxsplit=1)
    if (
        len(cover) == 2
        and any(r.intent == "order" for r in requests)
        and re.search(r"\b(?:skip|omit|leave out)\b", cover[0], re.I)
        and not re.search(r"\b(?:cancel\w*|void|withdraw|stop)\b", cover[0], re.I)
    ):
        return [r for r in requests if r.intent != "cancellation" or r.order_number or r.customer_po]
    return requests
