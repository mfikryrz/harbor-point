from django.template.loader import render_to_string
from django.test.html import parse_html


def test_release_event_shows_the_historical_order_and_distinct_credit_amounts():
    detail = {
        "after": {"order": "SO-001", "status": "OPEN", "reserved_credit": "12.30",
                  "lines": [{"sku": "SKU-01", "line_no": 1, "quantity": 3, "shipped": 0, "price": "4.10"}]},
        "total_usd": "12.30", "customer_commitment": "50.00", "inventory_deltas": {"SKU-01": 3},
    }
    html = render_to_string("console/event.html", {"event": {"kind": "order_released", "detail": detail}})
    assert 'href="/orders/SO-001/"' in html
    assert "1 order line</summary>" in html
    document = parse_html(html)
    assert parse_html('<td data-label="Unit price">$4.10</td>') in document
    assert parse_html('<td data-label="Line total">$12.30</td>') in document
    assert "0 shipped" in html and "+3" in html
    assert "$50.00" in html
    assert "Event details" not in html


def test_release_without_an_order_snapshot_keeps_its_recorded_details():
    html = render_to_string("console/event.html", {
        "event": {"kind": "order_released", "detail": {"operator_note": "Verified manually"}},
    })
    assert "Verified manually" in html
    assert "release-record" not in html
