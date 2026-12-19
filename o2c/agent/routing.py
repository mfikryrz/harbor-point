"""Ground independent service-desk tasks in explicit customer language."""

import re

from o2c.agent.provider import business_text
from o2c.agent.schema import Request

RETURN = re.compile(
    r"\b(?:take\b[^.?!\n]{0,65}\bback|return (?:the|these|those|our|my|some|\d+)|"
    r"request (?:a |an )?return|return authori[sz]ation)\b",
    re.I,
)
BILLING = re.compile(r"\b(?:invoice|billing)\b", re.I)
DISPUTE = re.compile(
    r"\b(?:reduc\w*|charg\w*|disput\w*|refund\w*|adjust\w*|incorrect|credit|wrong|overbill\w*)\b", re.I
)
MISSING_DELIVERY = re.compile(
    r"\b(?:never|not|hasn['’]t|didn['’]t|wasn['’]t)\s+(?:yet\s+)?"
    r"(?:came|come|arrived?|received?|delivered|here)\b|\bstill waiting for (?:our |my |the )?(?:order|shipment|delivery)\b",
    re.I,
)
ONBOARDING = re.compile(
    r"\b(?:how (?:do|can|should) (?:we|i) pay|set(?:ting)? up (?:a |an |our |my )?(?:new )?(?:credit )?account|"
    r"apply for (?:credit|terms)|open (?:a|an) (?:new |trade )?account)\b",
    re.I,
)
NEW_PURCHASE = re.compile(
    r"\b(?:send|ship|deliver|supply|order|need|buy|book|add)\s+(?:(?:us|me|another|also)\s+)*"
    r"(?:\d+\s*(?:cs|case|box|roll|each|ea)\b|\d+\s+(?:cases|boxes|rolls)\b|the following\b|these items\b)|"
    r"\b(?:place|book) (?:a |an |another )?(?:new )?order\b",
    re.I,
)


def support_routes(requests, tools):
    """Supplement distinct non-mutating requests. A statement about an old invoice cannot open an order."""
    body = re.split(
        r"(?:-{2,}\s*)?forwarded message|^From:", business_text(tools.email), maxsplit=1, flags=re.I | re.M
    )[0]
    clauses = [s.strip() for s in re.split(r"(?<=[?!.])\s+|\n+", body) if s.strip()]
    quotes = {}
    for clause in clauses:
        if RETURN.search(clause):
            quotes.setdefault("return", clause)
        if BILLING.search(clause) and DISPUTE.search(clause):
            quotes.setdefault("billing", clause)
        if MISSING_DELIVERY.search(clause) and re.search(r"\b(?:order|shipment|delivery)\b", clause, re.I):
            quotes.setdefault("complaint", clause)
        if not tools.customer and not tools.customer_candidates and ONBOARDING.search(clause):
            quotes.setdefault("onboarding", clause)
    if not quotes:
        return requests, {}

    service_only = bool({"return", "billing"} & quotes.keys()) and not NEW_PURCHASE.search(body)
    kept = []
    for r in requests:
        if service_only and r.intent in {"order", "revision", "cancellation", "resend"}:
            continue
        if r.intent in quotes:
            continue  # The guaranteed service route uses its directly verified source below.
        if r.intent in {"other", "complaint"} and service_only and "complaint" not in quotes:
            continue
        kept.append(r)

    # Order references in support tickets are optional and remain account scoped.
    references = (
        [
            o
            for o in tools.past()
            if any(
                value and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", body, re.I)
                for value in (o.pk, o.customer_po)
            )
        ]
        if {"billing", "return"} & quotes.keys()
        else []
    )
    related = references[0] if len(references) == 1 else None
    for intent, evidence in quotes.items():
        kept.append(
            Request(
                intent=intent,
                evidence=evidence,
                destination=None,
                customer_po=None,
                order_number=related.pk if related and intent in {"return", "billing"} else None,
                requested_date=None,
                history_reference="none",
                mentions_attachment=False,
                items=[],
            )
        )
    return kept, quotes
