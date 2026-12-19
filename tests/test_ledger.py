"""Financial and stock invariants run against a real, disposable PostgreSQL database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier

import pytest
from django.conf import settings
from django.contrib.auth.models import Permission, User
from django.db import connections

from o2c.erp.models import Contact, Customer, CustomerPricePolicy, Inventory, Product, SalesOrder, SalesOrderLine
from o2c.ingest.loader import load_pack
from o2c.jobs.models import FlowControl
from o2c.workflow.models import AuditEvent, Case, Email, Notification, Proposal, ProposalLine
from o2c.workflow.services import (
    LedgerError, approve_price, edit_draft, effective_price, queue_shortage, reject, release,
    submit_price, undo_revision,
)

pytestmark = pytest.mark.django_db
PACK = settings.BASE_DIR / "harbor_point_data_pack.zip"


@pytest.fixture(autouse=True)
def seed():
    load_pack(PACK)


@pytest.fixture
def operator():
    person = User.objects.create_user("operations")
    person.user_permissions.add(Permission.objects.get(codename="operate"))
    return person


@pytest.fixture
def approver():
    person = User.objects.create_user("specialist")
    person.user_permissions.add(Permission.objects.get(codename="approve_price"))
    return person


def proposal(email_id="E001", customer_id="C001", **values):
    email = Email.objects.get(pk=email_id)
    customer = Customer.objects.get(pk=customer_id)
    case = values.pop("case", None) or Case.objects.create(title=email.subject, intent="order")
    obj = Proposal.objects.create(
        case=case, source_email=email, customer=customer,
        ship_to=customer.addresses.get(is_default=True), business_date=email.business_date, **values,
    )
    return obj


def line(p, sku, qty, request_price=None):
    return ProposalLine.objects.create(
        proposal=p, product_id=sku, quantity=qty, description=sku,
        unit_price=effective_price(p.customer_id, sku, p.business_date), requested_price=request_price,
    )


def test_opening_balances_and_seed_are_preserved_after_retry():
    assert (Customer.objects.count(), Product.objects.count(), SalesOrder.objects.count(), Email.objects.count()) == (
        20, 30, 9, 40)
    assert list(Email.objects.filter(pk__in=["E016", "E017", "E033"]).values_list("pk", flat=True)) == [
        "E033", "E017", "E016",
    ]
    for stock in Inventory.objects.all():
        existing_lines = SalesOrderLine.objects.filter(product_id=stock.product_id,
                                                       order__status__in=["OPEN", "PARTIALLY_SHIPPED"])
        assert stock.allocated == sum(r.qty_ordered - r.qty_shipped for r in existing_lines)
    p = proposal()
    for sku, qty in [("HPS-1408", 4), ("HPS-1402", 6), ("HPS-1502", 2)]:
        line(p, sku, qty)
    first = release(p.pk, 1)
    again = release(p.pk, 1)
    assert again.order_id == first.order_id
    assert SalesOrder.objects.count() == 10
    assert first.order.reserved_credit == Decimal("672.00")
    assert AuditEvent.objects.filter(proposal=p, kind="order_released").count() == 1
    second_import = load_pack(PACK)
    assert not second_import.created
    assert second_import.counts["sales_orders"] == 9
    assert Customer.objects.get(pk="C001").open_balance == 4200
    assert Customer.objects.get(pk="C001").committed_credit == 672
    assert Inventory.objects.get(pk="HPS-1402").available == 19


def test_contract_date_is_business_date_and_both_edges_are_inclusive():
    assert effective_price("C002", "HPS-1403", date(2026, 4, 1)) == 70
    assert effective_price("C002", "HPS-1403", date(2026, 9, 30)) == 70
    assert effective_price("C002", "HPS-1403", date(2026, 11, 2)) == 78


@pytest.mark.parametrize(("mail", "customer", "sku", "qty", "code"), [
    ("E007", "C009", "HPS-1408", 1, "credit"),
    ("E006", "C006", "HPS-1408", 10, "credit"),
    ("E008", "C016", "HPS-1405", 15, "stock"),
    ("E019", "C015", "HPS-1004", 4, "policy"),
    ("E013", "C008", "HPS-1408", 1, "identity"),
])
def test_hard_checks_never_partially_apply(mail, customer, sku, qty, code):
    p = proposal(mail, customer)
    line(p, sku, qty)
    with pytest.raises(LedgerError) as exc:
        release(p.pk, 1)
    assert exc.value.code == code
    assert SalesOrder.objects.count() == 9
    assert not AuditEvent.objects.filter(kind="order_released").exists()


def test_unavailable_inventory_is_never_reported_as_verified_shortage():
    p = proposal()
    line(p, "HPS-1408", 1)
    Inventory.objects.filter(pk="HPS-1408").delete()
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version)
    assert exc.value.code == "unavailable"
    assert not Notification.objects.exists()


def test_duplicate_customer_po_and_split_shipments():
    mike = proposal("E005", "C005", customer_po="FIT-44")
    line(mike, "HPS-1408", 1)
    release(mike.pk, 1)
    second = proposal("E005", "C005", customer_po="FIT-44", case=mike.case)
    second.ship_to_id = "S007"
    second.save()
    line(second, "HPS-1408", 1)
    release(second.pk, 1)
    other = proposal("E005", "C005", customer_po="fit-44")
    line(other, "HPS-1408", 1)
    with pytest.raises(LedgerError) as exc:
        release(other.pk, 1)
    assert exc.value.code == "duplicate"


def test_stale_edits_and_approval_are_distinct(operator, approver):
    p = proposal("E025", "C010", status="review")
    row = line(p, "HPS-1406", 6, Decimal("30"))
    with pytest.raises(LedgerError) as exc:
        release(p.pk, 1, operator)
    assert exc.value.code == "price"
    p = submit_price(p.pk, 1, operator, note="Email claims a phone offer")
    assert p.status == "price_review"
    with pytest.raises(LedgerError) as exc:
        approve_price(p.pk, p.version, operator, "Verified with Mike")
    assert exc.value.code == "forbidden"
    p = approve_price(p.pk, p.version, approver, "Verified offer directly with Mike")
    assert p.price_approved_version == p.version
    p = edit_draft(p.pk, p.version, operator, lines=[{"id": row.pk, "quantity": 8}])
    assert p.price_approved_version is None
    assert SalesOrder.objects.count() == 9
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version - 1, operator)
    assert exc.value.code == "conflict"
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version, operator)
    assert exc.value.code == "price"
    p = submit_price(p.pk, p.version, operator)
    p = approve_price(p.pk, p.version, approver, "Eight cases confirmed")
    p = release(p.pk, p.version, operator)
    assert p.order.lines.get().unit_price == 30
    assert Product.objects.get(pk="HPS-1406").list_price == 34


def test_inclusive_discount_thresholds_and_order_value(operator):
    p = proposal("E025", "C010", status="review")
    Product.objects.filter(pk="HPS-1406").update(list_price=25)
    row = line(p, "HPS-1406", 10, Decimal("22.50"))
    p = submit_price(p.pk, 1, operator)
    assert p.status == "review"
    assert p.price_approved_by == "policy:standard-v1"
    assert not p.order_id
    p = edit_draft(p.pk, p.version, operator, lines=[{"id": row.pk, "quantity": 11}])
    p = submit_price(p.pk, p.version, operator)
    assert p.status == "price_review"
    assert not p.price_approved_by


def test_customer_delegation_is_dated_and_documented(operator):
    p = proposal("E025", "C010", status="review")
    line(p, "HPS-1406", 6, "30.00")
    CustomerPricePolicy.objects.create(customer=p.customer, reference="Signed-November-terms",
                                       valid_from=p.business_date, valid_to=p.business_date,
                                       max_line_percent=12, max_order_discount=24)
    p = submit_price(p.pk, 1, operator)
    assert p.price_approved_by == "policy:Signed-November-terms"
    FlowControl.objects.create(action="price", enabled=False, reason="Reported issue")
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version, operator)
    assert exc.value.code == "price"


def test_operator_can_edit_without_writing_erp_and_resolve_missing_contact(operator):
    p = proposal("E013", "C008", status="review", reasons=["Verify customer"])
    row = line(p, "HPS-1408", 1)
    patch = [{"id": row.pk, "quantity": 2}]
    p = edit_draft(p.pk, 1, operator, header={"resolve_reasons": True}, lines=patch, note="Confirmed by known buyer Nora")
    assert not p.order_id and p.version == 2 and p.status == "review"
    retry = edit_draft(p.pk, 1, operator, header={"resolve_reasons": True}, lines=patch, note="Confirmed by known buyer Nora")
    assert retry.version == p.version
    with pytest.raises(LedgerError) as exc:
        edit_draft(p.pk, 1, operator, lines=[{"id": row.pk, "quantity": 7}])
    assert exc.value.code == "conflict"
    assert release(p.pk, 2, operator).order.customer_id == "C008"


def test_revision_reversal_restores_stock_and_credit(operator):
    order = SalesOrder.objects.get(pk="SO-24051")
    p = proposal("E004", "C003", action="revise", target_order=order, target_version=1)
    line(p, "HPS-1103", 25)
    p = release(p.pk, 1)
    assert p.order.lines.get(product_id="HPS-1103").qty_ordered == 25
    assert Inventory.objects.get(pk="HPS-1103").allocated == 35
    assert Customer.objects.get(pk="C003").committed_credit == 330
    p = undo_revision(p.pk, p.version, operator)
    assert p.status == "reverted"
    assert p.order.lines.get(product_id="HPS-1103").qty_ordered == 20
    assert Inventory.objects.get(pk="HPS-1103").allocated == 30
    assert Customer.objects.get(pk="C003").committed_credit == 0


def test_cannot_reverse_after_further_changes(operator):
    order = SalesOrder.objects.get(pk="SO-24051")
    p = proposal("E004", "C003", action="revise", target_order=order, target_version=1)
    line(p, "HPS-1103", 18)
    p = release(p.pk, 1)
    # Simulate a shipping update in the ERP even if that connector forgot to bump the version.
    SalesOrderLine.objects.filter(order=order, product_id="HPS-1103").update(qty_shipped=4)
    with pytest.raises(LedgerError) as exc:
        undo_revision(p.pk, p.version, operator)
    assert exc.value.code == "conflict"


def test_revision_cannot_bind_a_different_po_or_silently_drop_a_new_deadline(operator):
    order = SalesOrder.objects.get(pk="SO-24051")
    p = proposal("E004", "C003", action="revise", target_order=order, target_version=1,
                 customer_po="OTHER-PO", requested_date=date(2026, 11, 30))
    line(p, "HPS-1103", 25)
    with pytest.raises(LedgerError, match="PO does not match"):
        release(p.pk, 1, operator)
    p.customer_po = order.customer_po
    p.save(update_fields=["customer_po"])
    with pytest.raises(LedgerError, match="delivery date"):
        release(p.pk, 1, operator)
    assert order.lines.get(product_id="HPS-1103").qty_ordered == 20


def test_shipments_and_order_ownership_survive_review(operator):
    partial = SalesOrder.objects.get(pk="SO-24052")
    p = proposal("E005", "C005", action="revise", target_order=partial, target_version=1)
    row = line(p, "HPS-1305", 5)
    # Original booking has an existing unit price, and six selling units already shipped.
    row.unit_price = partial.lines.get(product_id=row.product_id).unit_price
    row.save()
    with pytest.raises(LedgerError):
        release(p.pk, 1)
    with pytest.raises(LedgerError) as exc:
        release(p.pk, 1, operator)
    assert "shipped" in str(exc.value)
    p = edit_draft(p.pk, p.version, operator, lines=[{"id": row.pk, "quantity": 8}])
    p = release(p.pk, p.version, operator)
    assert p.order.lines.get(product_id="HPS-1305").qty_shipped == 6
    assert Inventory.objects.get(pk="HPS-1305").allocated == 10


def test_cancel_open_order_releases_open_quantities_only(operator):
    order = SalesOrder.objects.get(pk="SO-24055")
    p = proposal("E017", "C012", action="cancel", target_order=order, target_version=1, status="review")
    p = release(p.pk, p.version, operator)
    assert p.order.status == "CANCELLED"
    assert Inventory.objects.get(pk="HPS-1201").allocated == 12
    assert p.order.lines.count() == 2
    assert Customer.objects.get(pk="C012").open_balance == 3000


def test_failing_after_inventory_save_rolls_everything_back(monkeypatch):
    p = proposal()
    line(p, "HPS-1408", 3)
    def interrupted(*args, **kwargs):
        raise RuntimeError("simulated crash after allocation")
    monkeypatch.setattr(SalesOrder, "save", interrupted)
    with pytest.raises(RuntimeError, match="simulated crash"):
        release(p.pk, p.version)
    assert Inventory.objects.get(pk="HPS-1408").allocated == 0
    assert Customer.objects.get(pk="C001").committed_credit == 0
    assert SalesOrder.objects.count() == 9
    assert not p.events.exists()


def test_shortage_notification_is_idempotent_and_separate(operator):
    p = proposal("E008", "C016", status="blocked")
    first = queue_shortage(p, p.source_email.sender, "15 cases requested, none available.")
    second = queue_shortage(p, p.source_email.sender, "15 cases requested, none available.")
    assert first.pk == second.pk
    assert Notification.objects.get(pk=first.pk).status == "pending"
    p = reject(p.pk, p.version, operator, "The event deadline has passed")
    assert p.status == "rejected" and p.order_id is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("same_proposal", [True, False])
def test_simultaneous_release_cannot_repeat_or_oversell(same_proposal):
    if connections["default"].vendor != "postgresql":
        pytest.skip("Row-level lock assertions require PostgreSQL")
    Inventory.objects.filter(pk="HPS-1408").update(on_hand=1)
    one = proposal()
    line(one, "HPS-1408", 1)
    if same_proposal:
        two = one
    else:
        two = proposal("E005", "C005")
        line(two, "HPS-1408", 1)
    barrier = Barrier(2)

    def buy(pk):
        try:
            barrier.wait(timeout=5)
            return release(pk, 1).order_id
        except LedgerError as exc:
            return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(buy, [one.pk, two.pk]))
    if same_proposal:
        assert len(set(results)) == 1 and results[0].startswith("SO-")
    else:
        assert sum(res.startswith("SO-") for res in results) == 1 and "stock" in results
    assert Inventory.objects.get(pk="HPS-1408").allocated == 1
    assert SalesOrder.objects.count() == 10


def test_verified_receipt_changes_on_hand_once_and_requires_fresh_release(operator):
    from o2c.workflow.services import record_receipt
    p = proposal("E008", "C016", status="blocked", reasons=["Verified stock shortage"])
    line(p, "HPS-1405", 15)
    inputs = {"sku": "HPS-1405", "quantity": 15, "reference": "goods-note-287/1",
              "note": "Physical count at receiving dock, supplier goods note 287 line 1."}
    with pytest.raises(LedgerError) as exc:
        record_receipt(p.pk, None, **inputs)
    assert exc.value.code == "forbidden"
    first = record_receipt(p.pk, operator, **inputs)
    second = record_receipt(p.pk, operator, **inputs)
    assert first.pk == second.pk
    assert first.on_hand_before == 0 and first.on_hand_after == 15
    assert Inventory.objects.get(pk=inputs["sku"]).available == 15
    assert p.events.filter(kind="stock_receipt_verified").count() == 1
    with pytest.raises(LedgerError) as exc:
        record_receipt(p.pk, operator, **{**inputs, "quantity": 20})
    assert exc.value.code == "conflict"
    p.refresh_from_db()
    assert p.status == "blocked" and not p.order_id
    p = edit_draft(p.pk, p.version, operator, header={"resolve_reasons": True},
                   note="Verified received inventory and delivery capacity for the original deadline.")
    Customer.objects.filter(pk="C016").update(status="CREDIT_HOLD")
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version, operator)
    assert exc.value.code == "credit" and Inventory.objects.get(pk=inputs["sku"]).allocated == 0
    Customer.objects.filter(pk="C016").update(status="ACTIVE")
    p = release(p.pk, p.version, operator)
    assert p.order_id and Inventory.objects.get(pk=inputs["sku"]).available == 0
    assert record_receipt(p.pk, operator, **inputs).pk == first.pk


@pytest.mark.django_db(transaction=True)
def test_concurrent_customer_credit_cannot_be_used_twice():
    if connections["default"].vendor != "postgresql":
        pytest.skip("Credit locking requires PostgreSQL")
    # Each order fits individually. The account has room for only one of them.
    Customer.objects.filter(pk="C001").update(credit_limit=4300)
    proposals = [proposal(customer_po=po) for po in ("ORDER-A", "ORDER-B")]
    for p in proposals:
        line(p, "HPS-1408", 2)
    barrier = Barrier(2)

    def buy(pk):
        try:
            barrier.wait(timeout=5)
            return release(pk, 1).status
        except LedgerError as exc:
            return exc.code
        finally:
            connections.close_all()
    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(buy, [p.pk for p in proposals]))
    assert sorted(results) == ["credit", "released"]
    assert Customer.objects.get(pk="C001").committed_credit == 90
    assert Inventory.objects.get(pk="HPS-1408").allocated == 2


def test_registered_sender_cannot_be_rebound_even_with_operator_attestation(operator):
    p = proposal()
    line(p, "HPS-1408", 1)
    with pytest.raises(LedgerError) as exc:
        edit_draft(p.pk, 1, operator, header={"customer_id": "C020", "ship_to_id": "S023",
                   "resolve_reasons": True, "customer_confirmed": True}, note="Operator supplied note")
    assert exc.value.code == "identity"
    p.refresh_from_db()
    assert p.customer_id == "C001" and p.version == 1
    # Existing/corrupt data is checked again at the commit boundary.
    Proposal.objects.filter(pk=p.pk).update(customer_id="C020", ship_to_id="S023",
                                            evidence={"verified_customer_id": "C020"})
    with pytest.raises(LedgerError) as exc:
        release(p.pk, 1, operator)
    assert exc.value.code == "identity" and SalesOrder.objects.count() == 9


def test_substitution_cannot_skip_buyer_confirmation_via_blank_draft(operator):
    p = proposal(status="review")
    old = line(p, "HPS-1408", 1)
    p = edit_draft(p.pk, p.version, operator, lines=[{"id": old.pk, "product_id": None}])
    change = [{"id": old.pk, "product_id": "HPS-1406"}]
    with pytest.raises(LedgerError) as exc:
        edit_draft(p.pk, p.version, operator, lines=change, note="Operator found an alternate product")
    assert exc.value.code == "confirmation"
    p = edit_draft(p.pk, p.version, operator, header={"customer_confirmed": True},
                   lines=change, note="Maria confirmed HPS-1406 by telephone")
    assert p.status == "review" and p.order_id is None
    assert p.events.filter(kind="draft_edited").last().detail["customer_confirmed"] is True


def test_shared_contact_requires_verified_selection_from_its_registered_accounts(operator):
    p = proposal(status="review")
    Contact.objects.create(customer_id="C020", email=p.source_email.sender, name="Shared buyer", role="Purchasing")
    line(p, "HPS-1408", 1)
    with pytest.raises(LedgerError) as exc:
        release(p.pk, p.version, operator)
    assert exc.value.code == "identity"
    with pytest.raises(LedgerError) as exc:
        edit_draft(p.pk, p.version, operator, header={"customer_id": "C010", "resolve_reasons": True},
                   note="Operator-supplied verification")
    assert exc.value.code == "identity"
    selected = edit_draft(p.pk, p.version, operator, header={"customer_id": "C020", "ship_to_id": "S023",
                          "resolve_reasons": True}, note="Purchasing contact confirmed the paying account")
    assert selected.evidence["verified_customer_id"] == "C020"


def test_conflicting_source_sku_cannot_silently_be_replaced_during_first_match(operator):
    p = proposal(status="review", evidence={"lines": [{"explicit_sku": "HPS-1408"}]})
    row = ProposalLine.objects.create(proposal=p, description="Conflicting buyer description", quantity=1,
                                      issues=["Description conflicts with explicit SKU HPS-1408."])
    selected = [{"id": row.pk, "product_id": "HPS-1406", "resolve_issues": True}]
    with pytest.raises(LedgerError) as exc:
        edit_draft(p.pk, p.version, operator, lines=selected, note="Chose the other description")
    assert exc.value.code == "confirmation"
    p = edit_draft(p.pk, p.version, operator, header={"customer_confirmed": True}, lines=selected,
                   note="Buyer confirmed HPS-1406 when called about conflicting SKU")
    assert p.lines.get().product_id == "HPS-1406" and p.status == "review"


def test_changing_deadline_po_or_buyers_price_requires_recorded_confirmation(operator):
    p = proposal("E025", "C010", requested_date=date(2026, 11, 6), customer_po="C-888")
    row = line(p, "HPS-1406", 6, Decimal("30"))
    for header, lines in [
        ({"requested_date": None}, []), ({"customer_po": ""}, []), ({}, [{"id": row.pk, "requested_price": None}])
    ]:
        with pytest.raises(LedgerError) as exc:
            edit_draft(p.pk, p.version, operator, header=header, lines=lines, note="Reviewed by operations")
        assert exc.value.code == "confirmation"
    p = edit_draft(p.pk, p.version, operator, header={"customer_confirmed": True},
                   lines=[{"id": row.pk, "requested_price": None}], note="Ben confirmed USD 34/case")
    assert p.status == "review"
    p = release(p.pk, p.version, operator)
    assert p.order.lines.get().unit_price == 34
