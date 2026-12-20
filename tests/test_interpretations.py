from types import SimpleNamespace

from django.template.loader import render_to_string

from o2c.console.interpretations import attach_interpretations


def event(email, intents, **extra):
    return SimpleNamespace(kind="agent_interpretation", case_id=7, detail={
        "email_id": email, "model_intents": intents, "model": "technical-model", **extra,
    })


def test_legacy_event_only_uses_its_own_source_and_interpreted_intents():
    original = event("E040", ["order"])
    resend = event("E041", ["resend"])
    rows = [
        (7, "E040", {"intent": "order", "summary": "PO BV-0420", "lines": [{"source": "10 cases of napkins"}]}),
        (7, "E040", {"intent": "billing", "summary": "Separate policy route"}),
        (8, "E040", {"intent": "order", "summary": "Different case"}),
    ]
    attach_interpretations([original, resend], rows)
    html = render_to_string("console/event.html", {"event": original})
    for value in ["1 item line.", "10 cases of napkins", "PO BV-0420", "/cases/7/#source-E040"]:
        assert value in html
    for value in ["Separate policy route", "Different case", "technical-model", "JSON"]:
        assert value not in html
    assert len(resend.requests_read) == 1
    assert "resending" in resend.requests_read[0]["headline"]
    assert not resend.requests_read[0]["lines"]


def test_original_interpretation_survives_a_different_routing_decision():
    recorded = event("E018", ["revision"], interpreted_requests=[
        {"intent": "revision", "summary": "Adjust my <invoice>"},
    ])
    attach_interpretations([recorded], [(7, "E018", {"intent": "billing"})])
    html = render_to_string("console/event.html", {"event": recorded})
    assert "requesting a change" in html and "Adjust my &lt;invoice&gt;" in html
    assert "billing question" not in html
