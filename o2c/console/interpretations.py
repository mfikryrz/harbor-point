"""Operator descriptions derived from the evidence saved during intake."""
from collections import defaultdict

from o2c.workflow.models import Proposal


INTENTS = {
    "order": "The buyer is placing a purchase order",
    "revision": "The buyer is requesting a change to an existing order",
    "cancellation": "The buyer is requesting an order cancellation",
    "resend": "The sender is resending an earlier request",
    "quote": "The buyer is asking for a quotation",
    "billing": "The sender is raising a billing question",
    "return": "The buyer is requesting a return",
    "complaint": "The sender is reporting a service issue",
    "onboarding": "The sender is asking about setting up a customer account",
    "automatic_reply": "The message was identified as an automatic reply",
    "spam": "The message was identified as spam",
    "other": "The request could not be classified more specifically",
}


def describe(intent, evidence):
    headline = INTENTS.get(intent, "The request type was not recorded")
    lines = [line["source"] for line in evidence.get("lines", []) if line.get("source")]
    if intent == "order" and lines:
        headline += f" with {len(lines)} item line{'s' if len(lines) != 1 else ''}"
    excerpt = evidence.get("routing_evidence", {}).get("quote") or evidence.get("summary", "")
    return {"headline": headline + ".", "lines": lines, "excerpt": excerpt,
            "destination": evidence.get("destination")}


def attach_interpretations(events, evidence_rows=None):
    interpretations = [event for event in events if event.kind == "agent_interpretation"]
    if not interpretations:
        return
    legacy_emails = {event.detail.get("email_id") for event in interpretations
                     if "interpreted_requests" not in event.detail}
    if evidence_rows is None:
        evidence_rows = Proposal.objects.filter(source_email_id__in=legacy_emails).order_by("pk").values_list(
            "case_id", "source_email_id", "evidence")
    by_source = defaultdict(list)
    for case_id, email_id, evidence in evidence_rows:
        if email_id in legacy_emails:
            by_source[case_id, email_id].append(evidence)

    for event in interpretations:
        requests = event.detail.get("interpreted_requests")
        if requests is None:
            evidence = by_source[event.case_id, event.detail.get("email_id")]
            requests = []
            for intent in dict.fromkeys(event.detail.get("model_intents", [])):
                matches = [row for row in evidence if row.get("intent") == intent]
                requests.extend(matches or [{"intent": intent}])
        event.requests_read = [describe(request["intent"], request) for request in requests]
