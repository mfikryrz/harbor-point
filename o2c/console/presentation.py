"""Operator-facing labels based on the original request and the current draft."""
import re

from django.utils.text import Truncator

from o2c.workflow.models import Proposal


GENERIC_SUBJECTS = {"", "more", "order", "new order", "reorder", "restock", "supplies", "(no subject)"}


def item_phrase(line):
    text = " ".join((line.get("source") or "").split())
    count = line.get("requested_quantity")
    if isinstance(count, (int, float)):
        quantity = re.escape(f"{count:g}")
        prefix = rf"^(?:please send )?{quantity}\s+(?:(?:cs|cases?|boxes|rolls?|ea)\s+(?:of\s+)?)?"
        text = re.sub(prefix, "", text, flags=re.I)
    return text


def request_title(proposal):
    """Use short buyer phrases for vague subjects, without guessing an unresolved product."""
    lines = proposal.evidence.get("lines") or []
    topic = " and ".join(filter(None, (item_phrase(line) for line in lines[:2])))
    if len(lines) > 2 or len(topic) > 75:
        topic = f"{len(lines)} requested item{'s' if len(lines) != 1 else ''}"
    if not topic:
        topic = proposal.customer_po or proposal.case.intent.replace("_", " ")
    topic = topic[:1].upper() + topic[1:]
    account = proposal.customer.name if proposal.customer_id else ""
    return Truncator(" — ".join(filter(None, (account, topic)))).chars(120)


def attach_case_titles(cases, proposals=None):
    """Use one title per case, including cases with several proposals or source emails."""
    generic = []
    for case in cases:
        case.display_title = case.title or f"Case #{case.pk}"
        if case.title.strip().casefold() in GENERIC_SUBJECTS:
            generic.append(case)
    if not generic:
        return
    if proposals is None:
        proposals = Proposal.objects.filter(case_id__in={c.pk for c in generic}).select_related(
            "customer", "case"
        ).order_by("pk")
    first = {}
    for proposal in proposals:
        if proposal.case_id not in first or proposal.pk < first[proposal.case_id].pk:
            first[proposal.case_id] = proposal
    for case in generic:
        if case.pk in first:
            case.display_title = request_title(first[case.pk]) or case.display_title


def describe_line(line, evidence):
    line.buyer_text = evidence.get("source")
    line.requested_quantity = evidence.get("requested_quantity")
    line.source_unit = evidence.get("source_unit")
    line.review_notes = list(line.issues)
    if not line.product_id:
        phrase = item_phrase(evidence)
        line.requested_item = phrase[:1].upper() + phrase[1:]
        candidates = evidence.get("candidates") or []
        suggested = evidence.get("model_suggested_sku")
        line.suggestion = next(
            (item for item in candidates if suggested and item.get("sku") == suggested and item.get("status") == "ACTIVE"),
            None,
        )
        if len(candidates) > 1:
            line.review_notes = [
                "Several products matched. Confirm the correct SKU."
                if note.startswith("Multiple matching catalog items") else note
                for note in line.issues
            ]
        return
    if line.quantity is None and line.requested_quantity is not None and line.source_unit in (None, "", "unspecified"):
        line.unconfirmed_unit = True
        product = line.product
        unit = "case" if product.sell_uom == "CS" else "selling unit"
        question = f"Confirm the number of {unit}s with the buyer."
        if product.pack:
            question += f" Each {unit} of {product.pk} contains {product.pack}."
        line.unit_question = question
        line.review_notes = [
            note for note in line.issues
            if not note.startswith(("Confirm the quantity and selling unit", "Confirm 'unspecified' against"))
        ]
