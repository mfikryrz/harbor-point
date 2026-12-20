"""HTTP regressions for the operator controls, exercised against real ERP transactions."""
from decimal import Decimal

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from o2c.erp.models import Address, Inventory, SalesOrder
from o2c.jobs.models import FlowControl, Job
from o2c.workflow.models import AuditEvent, Case, Email, Notification, Proposal, ProposalLine


@pytest.fixture
def accounts(db, django_user_model):
    operator = django_user_model.objects.create_user("desk-operator")
    operator.user_permissions.add(Permission.objects.get(codename="operate", content_type__app_label="workflow"))
    approver = django_user_model.objects.create_user("desk-pricing")
    approver.user_permissions.add(Permission.objects.get(codename="approve_price", content_type__app_label="workflow"))
    return operator, approver


@pytest.fixture
def seeded(db):
    call_command("import_pack", verbosity=0)


def open_request(email_id, customer, address, *, action="create", status="review", reasons=None):
    email = Email.objects.get(pk=email_id)
    case = Case.objects.create(title=email.subject, intent="order")
    email.case = case
    email.status = "processed"
    email.save(update_fields=["case", "status"])
    return Proposal.objects.create(
        case=case, source_email=email, customer_id=customer, ship_to_id=address,
        business_date=email.business_date, action=action, status=status, reasons=reasons or [],
    )


def post_action(client, proposal, command, *, note="Verified over the phone."):
    return client.post(
        reverse("console:command", args=[proposal.pk, command]),
        {"version": proposal.version, "note": note},
    )


def edit_values(proposal, line, qty=6):
    return {
        "version": proposal.version,
        "customer": proposal.customer_id,
        "ship_to": proposal.ship_to_id,
        "customer_po": "LKB-TEST",
        "requested_date": "",
        "note": "Mike confirmed the price requested in the email.",
        "resolve_reasons": "on",
        "lines-TOTAL_FORMS": "1",
        "lines-INITIAL_FORMS": "1",
        "lines-MIN_NUM_FORMS": "0",
        "lines-MAX_NUM_FORMS": "1000",
        "lines-0-line_id": line.pk,
        "lines-0-product": line.product_id,
        "lines-0-quantity": qty,
        "lines-0-requested_price": "30.00",
    }


def test_authenticated_operations_and_post_only_commands(client, accounts, django_user_model, seeded):
    assert client.get("/").status_code == 302
    assert client.get("/login/").status_code == 200
    outsider = django_user_model.objects.create_user("outsider")
    client.force_login(outsider)
    assert client.get("/").status_code == 403
    client.force_login(accounts[0])
    assert client.get("/").status_code == 200
    assert client.get("/logout/").status_code == 405
    assert client.get("/emails/E025/").status_code == 200
    for url in ("/pricing/", "/mailbox/", "/activity/", "/controls/"):
        assert client.get(url).status_code == 200


def test_case_links_locations_and_counts(client, accounts, seeded):
    client.force_login(accounts[0])
    p = open_request("E005", "C005", "S006", status="released")
    for addr, state in (("S007", "released"), ("S008", "review")):
        Proposal.objects.create(case=p.case, action="create", status=state, customer=p.customer, ship_to_id=addr)
    response = client.get(reverse("console:case", args=[p.case_id]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "2 of 3 proposals released" in body
    assert all(name in body for name in ("Northgate", "Eastside", "Downtown"))
    assert response.context["summary"]["state"] == "review"
    assert client.get("/?state=review&q=E005").context["entries"].paginator.count == 1
    assert client.get("/?state=review&q=E015").context["entries"].paginator.count == 0
    duplicate = Email.objects.get(pk="E016")
    duplicate.case_id = p.case_id
    duplicate.save(update_fields=["case"])
    assert client.get("/emails/E016/").url == reverse("console:case", args=[p.case_id])


def test_reference_preview_uses_customer_contract_and_checks_access(client, accounts, seeded):
    p = open_request("E014", None, None)
    url = reverse("console:draft_reference", args=[p.pk])
    selection = {"customer": "C001", "sku": "HPS-1401"}
    assert client.get(url, selection).status_code == 302
    client.force_login(accounts[0])
    assert client.post(url, selection).status_code == 405
    result = client.get(url, selection)
    assert result.json() == {"price": "59.00", "unit": "CS", "pack": "200 containers"}
    assert "no-store" in result["Cache-Control"]
    assert client.get(url, {**selection, "customer": "C017"}).json()["price"] == "64.00"
    assert client.get(url, {**selection, "sku": "UNKNOWN"}).status_code == 404
    p.refresh_from_db()
    assert p.customer_id is None and p.version == 1 and not p.events.exists()


def test_reference_preview_respects_the_selected_revision_and_sender(client, accounts, seeded):
    client.force_login(accounts[1])
    p = open_request("E004", "C003", "S003", action="revise")
    original = SalesOrder.objects.get(pk="SO-24051")
    original.lines.filter(product_id="HPS-1103").update(unit_price="62.50")
    url = reverse("console:draft_reference", args=[p.pk])
    selection = {"customer": "C003", "sku": "HPS-1103", "target_order": original.pk}
    assert client.get(url, selection).json()["price"] == "62.50"
    assert client.get(url, {**selection, "target_order": ""}).json()["price"] == "66.00"
    assert client.get(url, {**selection, "customer": "C001"}).status_code == 422
    assert client.get(url, {**selection, "target_order": "SO-24055"}).status_code == 404


def test_edit_price_approval_and_concurrent_view(client, accounts, seeded):
    operator, approver = accounts
    client.force_login(operator)
    p = open_request("E025", "C010", "S013", reasons=["The requested price differs from ERP."])
    line = ProposalLine.objects.create(
        proposal=p, product_id="HPS-1406", quantity=6, description="paper straws",
        unit_price=Decimal("34"), requested_price=Decimal("30"),
    )
    url = reverse("console:edit", args=[p.pk])
    initial_stock = Inventory.objects.get(pk=line.product_id).available
    initial_orders = SalesOrder.objects.count()
    assert "ERP reference" in client.get(url).content.decode()
    payload = edit_values(p, line)
    assert client.post(url, payload).status_code == 302
    p.refresh_from_db()
    assert not p.order_id
    assert Inventory.objects.get(pk=line.product_id).available == initial_stock
    assert SalesOrder.objects.count() == initial_orders
    stale = client.post(url, dict(payload, **{"lines-0-quantity": 7}))
    assert stale.status_code == 409
    assert ProposalLine.objects.get(pk=line.pk).quantity == 6
    assert post_action(client, p, "submit-price").status_code == 302
    p.refresh_from_db()
    assert p.status == "price_review"
    assert client.get("/pricing/").context["entries"].object_list[0].pk == p.pk
    assert post_action(client, p, "approve-price").status_code == 403
    assert "Approve special price" not in client.get(reverse("console:case", args=[p.case_id])).content.decode()
    client.force_login(approver)
    assert "Approve special price" in client.get(reverse("console:case", args=[p.case_id])).content.decode()
    assert post_action(client, p, "approve-price").status_code == 302
    p.refresh_from_db()
    client.force_login(operator)
    assert post_action(client, p, "release").status_code == 302
    p.refresh_from_db()
    assert p.status == "released"
    assert p.order.lines.get().unit_price == Decimal("30")
    order_page = client.get(reverse("console:order", args=[p.order_id]))
    assert order_page.status_code == 200
    assert "$180.00" in order_page.content.decode()
    assert Inventory.objects.get(pk=line.product_id).available == initial_stock - 6


def test_reject_notifications_feedback_controls_and_retry(client, accounts, seeded):
    operator, approver = accounts
    client.force_login(operator)
    p = open_request("E008", "C016", "S019", status="blocked", reasons=["No stock by requested date."])
    n = Notification.objects.create(
        case=p.case, proposal=p, recipient=p.source_email.sender, subject="Event cups",
        body="We cannot yet confirm the delivery date.", dedupe_key="ui-test-shortage",
    )
    assert "Event cups" not in client.get("/mailbox/").content.decode()
    assert "Event cups" in client.get("/mailbox/?state=outbox").content.decode()
    n.status = "delivered_simulated"
    n.delivered_at = timezone.now()
    n.save(update_fields=["status", "delivered_at"])
    assert "Delivered in simulation" in client.get("/mailbox/").content.decode()
    assert client.post(reverse("console:report", args=[p.case_id]), {"proposal": p.pk, "note": "Check the delivery promise."}).status_code == 302
    assert AuditEvent.objects.filter(kind="decision_reported", actor=operator.username, proposal=p).exists()
    assert client.get("/activity/?reported=1").context["entries"].paginator.count == 1
    change = {"action": "create", "enable": "no", "reason": "Confirmed regression in address matching."}
    assert client.post("/controls/", change).status_code == 403
    client.force_login(approver)
    assert client.post("/controls/", change).status_code == 302
    assert not FlowControl.objects.get(pk="create").enabled
    client.force_login(operator)
    job = Job.objects.create(kind="email", source="E022", sequence=timezone.now(), state="parked", attempts=4)
    assert "E022" in client.get("/controls/").content.decode()
    assert client.post(reverse("console:retry_job", args=[job.pk])).status_code == 302
    job.refresh_from_db()
    assert job.state == "pending"
    assert client.post(reverse("console:retry_job", args=[job.pk])).status_code == 409
    assert post_action(client, p, "reject", note="No available alternative.").status_code == 302
    p.refresh_from_db()
    assert p.status == "rejected"


def test_price_form_disallows_line_injection_and_wrong_destination(client, accounts, seeded):
    client.force_login(accounts[0])
    p = open_request("E025", "C010", "S013")
    line = ProposalLine.objects.create(proposal=p, product_id="HPS-1406", quantity=6, unit_price=34)
    payload = edit_values(p, line)
    url = reverse("console:edit", args=[p.pk])
    assert client.post(url, {**payload, "lines-0-line_id": line.pk + 20}).status_code == 409
    wrong_address = Address.objects.exclude(customer_id=p.customer_id).first()
    assert client.post(url, {**payload, "ship_to": wrong_address.pk}).status_code == 422
    p.refresh_from_db()
    assert p.version == 1


def test_unverified_customer_and_unresolved_lines_render_for_review(client, accounts, seeded):
    client.force_login(accounts[0])
    proposal = open_request("E014", None, None, reasons=["Account not verified."])
    ProposalLine.objects.create(proposal=proposal, description="Unresolved cups", issues=["Choose a catalog SKU."])
    assert client.get(reverse("console:case", args=[proposal.case_id])).status_code == 200
    assert client.get(reverse("console:edit", args=[proposal.pk])).status_code == 200
    assert client.post(reverse("console:report", args=[proposal.case_id]), {"proposal": "invalid", "note": "Issue"}).status_code == 400


def test_revision_undo_keeps_both_events_and_restores_quantity(client, accounts, seeded):
    client.force_login(accounts[0])
    proposal = open_request("E004", "C003", "S003", action="revise")
    original = SalesOrder.objects.get(pk="SO-24051")
    proposal.target_order = original
    proposal.target_version = original.version
    proposal.save(update_fields=["target_order", "target_version"])
    tissue = original.lines.get(product_id="HPS-1103")
    before = tissue.qty_ordered
    ProposalLine.objects.create(
        proposal=proposal, product_id=tissue.product_id, quantity=before + 5,
        unit_price=tissue.unit_price, description="Change toilet tissue quantity",
    )
    assert post_action(client, proposal, "release").status_code == 302
    proposal.refresh_from_db()
    assert original.lines.get(product_id=tissue.product_id).qty_ordered == before + 5
    assert "Undo revision" in client.get(reverse("console:case", args=[proposal.case_id])).content.decode()
    assert post_action(client, proposal, "undo", note="Customer confirmed the original quantity.").status_code == 302
    proposal.refresh_from_db()
    assert proposal.status == "reverted"
    assert original.lines.get(product_id=tissue.product_id).qty_ordered == before
    assert proposal.events.count() == 2


def test_verified_receipt_is_idempotent_and_keeps_order_on_hold(client, accounts, seeded):
    client.force_login(accounts[0])
    p = open_request("E008", "C016", "S019", status="blocked", reasons=["No cups available before the event."])
    ProposalLine.objects.create(proposal=p, product_id="HPS-1405", quantity=15, unit_price=82)
    receipt_url = reverse("console:receipt", args=[p.pk])
    assert client.post(receipt_url, {}).status_code == 404
    Notification.objects.create(
        case=p.case, proposal=p, recipient=p.source_email.sender, subject="Availability", body="No stock yet.",
        dedupe_key=f"shortage:{p.pk}:v1",
    )
    assert "Record verified stock receipt" in client.get(reverse("console:case", args=[p.case_id])).content.decode()
    data = {"reference": "RCV-008-1", "sku": "HPS-1405", "quantity": "15", "note": "Receipt confirmed at receiving dock."}
    stock = Inventory.objects.get(pk="HPS-1405").on_hand
    assert client.post(receipt_url, data).status_code == 302
    assert client.post(receipt_url, data).status_code == 302
    assert Inventory.objects.get(pk="HPS-1405").on_hand == stock + 15
    p.refresh_from_db()
    assert p.status == "blocked"
    assert p.order_id is None


def test_raising_a_quoted_price_requires_recorded_customer_confirmation(client, accounts, seeded):
    client.force_login(accounts[0])
    p = open_request("E025", "C010", "S013")
    line = ProposalLine.objects.create(proposal=p, product_id="HPS-1406", quantity=6, unit_price=34, requested_price=30)
    payload = {**edit_values(p, line), "lines-0-requested_price": "34.00"}
    url = reverse("console:edit", args=[p.pk])
    assert client.post(url, payload).status_code == 422
    line.refresh_from_db()
    assert line.requested_price == Decimal("30")
    verified = {**payload, "customer_confirmed": "on", "note": "Purchaser confirmed USD 34 per case."}
    assert client.post(url, verified).status_code == 302
    line.refresh_from_db()
    assert line.requested_price == Decimal("34")
    assert Proposal.objects.get(pk=p.pk).order_id is None


def test_corrected_return_and_invoice_tasks_show_independent_destinations(client, accounts, seeded):
    client.force_login(accounts[0])
    returned = open_request("E018", "C016", "S019", action="route", status="routed")
    returned.evidence = {"intent": "return"}
    returned.save(update_fields=["evidence"])
    Proposal.objects.create(
        case=returned.case, source_email=returned.source_email, customer=returned.customer,
        ship_to=returned.ship_to, action="route", status="routed", evidence={"intent": "billing"},
        target_order_id="SO-24056",
    )
    response = client.get(reverse("console:case", args=[returned.case_id]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "<h3>Returns desk</h3>" in body
    assert "<h3>Accounts receivable</h3>" in body
    assert reverse("console:order", args=["SO-24056"]) in body
