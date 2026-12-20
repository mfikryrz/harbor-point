"""Independent item, intent and operator checks, layered over the release oracle."""

import json
from pathlib import Path
from decimal import Decimal

CONTRACT = json.loads(Path(__file__).with_suffix(".json").read_text())
ROUTES = {
    "E014": ["onboarding"],
    "E018": ["billing", "return"],
    "E027": ["complaint"],
    "E028": ["automatic_reply"],
    "E029": ["spam"],
    "E030": ["billing"],
}
# Independent buyer counts in source units. None means the buyer omitted the count.
COUNTS = {
    "E002": [3, 2, 2],
    "E004": [25, 5],
    "E006": [8, 2],
    "E007": [6, 3],
    "E008": [15],
    "E009": [20, 10],
    "E010": [1],
    "E011": [10, 4, 2],
    "E013": [4, 6, 6],
    "E014": [5, 3],
    "E019": [4],
    "E020": [2, 10],
    "E021": [4, 4],
    "E022": [None, None],
    "E024": [4, 4, 2],
    "E025": [6],
    "E026": [6, 5],
    "E027": [3, 1],
    "E032": [4, 5],
    "E033": [12, 4],
    "E035": [2],
    "E037": [5, 2],
}


def check(email, proposals):
    key = email.pk
    if key not in CONTRACT:
        return []
    action, count, _ = CONTRACT[key]
    errors = []
    sales = [p for p in proposals if p.action != "route"]
    routes = sorted(p.evidence.get("intent") for p in proposals if p.action == "route")
    if routes != ROUTES.get(key, []):
        errors.append("incorrect service routes")
    wanted = [] if action in ("resend", "route") else [action] * (3 if key == "E005" else 1)
    if [p.action for p in sales] != wanted:
        errors.append("missing or extra order action")
    lines = [row for p in sales for row in p.lines.all()]
    sources = [row for p in sales for row in p.evidence.get("lines", [])]
    if len(lines) != count or len(sources) != count:
        errors.append("missing or invented item rows")
    if key in COUNTS and sorted(
        (r.get("requested_quantity") for r in sources), key=lambda v: v or 0
    ) != sorted(COUNTS[key], key=lambda v: v or 0):
        errors.append("incorrect source quantities")
    p = sales[0] if sales else None
    if not p:
        return errors
    if key in ("E010", "E036"):
        from o2c.workflow.clarifications import history

        prior = {o.pk for o in history(p) if o.reusable}
        if prior != ({"SO-24040"} if key == "E010" else {"SO-24053", "SO-24054"}) or p.target_order_id:
            errors.append("invalid historical order options")
    if key in ("E024", "E025"):
        sku, price, ref = ("HPS-1403", "70", "78") if key == "E024" else ("HPS-1406", "30", "34")
        if not any(
            r.product_id == sku and r.requested_price == Decimal(price) and r.unit_price == Decimal(ref)
            for r in lines
        ):
            errors.append("missing price exception")
    if key == "E026":
        pairs = {
            (line.product_id, source.get("requested_quantity"), source.get("requested_unit"), line.quantity)
            for line, source in zip(lines, sources)
        }
        if pairs != {("HPS-1001", 6, "box", None), ("HPS-1003", 5, "box", None)}:
            errors.append("glove size or pack error")
    if key == "E023" and (
        p.customer_po != "HV-3405"
        or p.ship_to_id != "S004"
        or not any("attachment" in reason for reason in p.reasons)
    ):
        errors.append("missing dock, PO or attachment warning")
    if key == "E036" and (str(p.requested_date) != "2026-11-06" or p.ship_to_id != "S001"):
        errors.append("repeat date or site error")
    if key == "E037" and not any(row.product_id == "HPS-1502" and row.quantity is None for row in lines):
        errors.append("unconfirmed bags treated as cases")
    if key in ("E004", "E017") and p.target_order_id != {"E004": "SO-24051", "E017": "SO-24055"}[key]:
        errors.append("wrong change target")
    if key in ("E019", "E020") and not any(r.product and r.product.status == "DISCONTINUED" for r in lines):
        errors.append("unconfirmed substitution")
    if key in ("E013", "E014") and p.customer_id:
        errors.append("unverified account")
    if key == "E032" and not any("past" in r for r in p.reasons):
        errors.append("missing deadline warning")
    if (
        key in ("E008", "E033")
        and not p.notifications.filter(
            recipient=email.sender, status="delivered_simulated", dedupe_key__startswith="shortage:"
        ).exists()
    ):
        errors.append("shortage message not delivered to buyer")
    return errors
