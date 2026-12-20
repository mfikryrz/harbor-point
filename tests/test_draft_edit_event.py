from django.template.loader import render_to_string

from o2c.console.templatetags.console_format import draft_edit_event


def test_draft_edit_matches_lines_by_id_and_shows_only_changes():
    detail = {
        "before": {"customer": "C017", "status": "review", "lines": [
            {"id": 68, "quantity": None, "product_id": "HPS-1502", "issues": ["Confirm quantity"]},
            {"id": 69, "quantity": 2, "product_id": None, "issues": ["Confirm variant"]},
        ]},
        "after": {"customer": "C017", "status": "review", "lines": [
            {"id": 69, "quantity": 2, "product_id": "HPS-1407", "unit_price": "52.00"},
            {"id": 68, "quantity": 5, "product_id": "HPS-1502"},
        ]},
        "operator_note": "Confirmed both lines.", "proposal_version": 2, "customer_confirmed": False,
    }
    groups = draft_edit_event(detail)["groups"]
    assert groups[0]["changes"] == [("SKU", "Not set", "HPS-1407"), ("ERP unit price", "Not set", "$52.00")]
    assert groups[1]["changes"] == [("Quantity", "Not set", "5")]
    html = render_to_string("console/event.html", {"event": {"kind": "draft_edited", "detail": detail}})
    for expected in ("Draft v2", "Needs review", "Confirmed both lines.", "Customer confirmation checkbox · Unchecked",
                     "Resolved · Confirm quantity", "Resolved · Confirm variant"):
        assert expected in html
    assert "C017" not in html and "Event details" not in html


def test_header_only_edit_and_unchanged_save():
    before = {"customer_po": "", "reasons": ["Verify identity"], "lines": []}
    after = {"customer_po": "PO-41", "reasons": ["Verify address"], "lines": []}
    group, = draft_edit_event({"before": before, "after": after})["groups"]
    assert group["changes"] == [("Customer PO", "Not set", "PO-41")]
    assert group["cleared"] == ["Verify identity"] and group["added"] == ["Verify address"]
    assert not draft_edit_event({"before": after, "after": after})["groups"]
