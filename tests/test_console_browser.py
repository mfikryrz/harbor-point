"""Real browser acceptance for the review path, run with O2C_BROWSER_TESTS=1."""
import os

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from playwright.sync_api import expect, sync_playwright

from o2c.erp.models import Inventory
from o2c.workflow.models import Case, Email, Proposal, ProposalLine


@pytest.mark.skipif(os.environ.get("O2C_BROWSER_TESTS") != "1", reason="Enable the installed Chromium browser suite with O2C_BROWSER_TESTS=1.")
@pytest.mark.django_db(transaction=True)
def test_price_review_in_browser(live_server, django_user_model):
    call_command("import_pack", verbosity=0)
    operator = django_user_model.objects.create_user("browser-operator", password="local-operator-test")
    approver = django_user_model.objects.create_user("browser-approver", password="local-approver-test")
    operator.user_permissions.add(Permission.objects.get(codename="operate", content_type__app_label="workflow"))
    approver.user_permissions.add(Permission.objects.get(codename="approve_price", content_type__app_label="workflow"))
    email = Email.objects.get(pk="E025")
    case = Case.objects.create(title=email.subject, intent="order")
    email.case, email.status = case, "processed"
    email.save(update_fields=["case", "status"])
    proposal = Proposal.objects.create(
        case=case, source_email=email, customer_id="C010", ship_to_id="S013", status="review",
        action="create", reasons=["Verify the verbally promised price."], business_date=email.business_date,
    )
    ProposalLine.objects.create(proposal=proposal, product_id="HPS-1406", quantity=6, unit_price=34, requested_price=30)
    initial_stock = Inventory.objects.get(pk="HPS-1406").available
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, channel="chromium", executable_path=os.environ.get("O2C_BROWSER_BINARY"),
        )
        page = browser.new_page(viewport={"width": 1280, "height": 920})
        page.goto(live_server.url)
        page.get_by_label("Username").fill(operator.username)
        page.get_by_label("Password").fill("local-operator-test")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="Order inbox")).to_be_visible()
        page.locator("#search").fill("E025")
        page.get_by_role("button", name="Filter").click()
        page.get_by_role("link", name=email.subject, exact=True).click()
        page.get_by_role("link", name="Edit draft").click()
        page.get_by_label("Proposed unit price").fill("32.00")
        expect(page.locator("[data-grand-total]")).to_have_text("$192.00")
        page.get_by_label("Proposed unit price").fill("30.00")
        expect(page.locator("[data-grand-total]")).to_have_text("$180.00")
        page.get_by_label("I verified and resolved the open order issues.").check()
        page.get_by_label("Verification note").fill("Confirmation of requested terms attached to this case.")
        page.get_by_role("button", name="Save draft").click()
        expect(page.get_by_text("Draft saved.", exact=False)).to_be_visible()
        page.get_by_text("Submit price", exact=True).click()
        page.get_by_label("Basis for the proposed price").fill("Operator verified the quoted agreement.")
        page.get_by_role("button", name="Submit for price check").click()
        expect(page.locator(".proposal .badge.price_review")).to_be_visible()
        expect(page.get_by_text("Approve special price", exact=True)).to_have_count(0)
        expect(page.get_by_text("ERP order", exact=True)).to_have_count(0)
        page.get_by_role("button", name="Sign out").click()
        page.get_by_label("Username").fill(approver.username)
        page.get_by_label("Password").fill("local-approver-test")
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("link", name="Price review", exact=True).click()
        page.get_by_role("link", name=email.subject, exact=True).click()
        page.get_by_text("Approve special price", exact=True).click()
        page.get_by_label("Verified commercial agreement").fill("Commercial approval verified.")
        page.get_by_role("button", name="Confirm price approval").click()
        page.get_by_role("button", name="Approve and release").click()
        expect(page.locator(".proposal .badge.released")).to_be_visible()
        expect(page.get_by_text("ERP order", exact=True)).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("link", name="Order inbox", exact=True).click()
        expect(page.get_by_role("heading", name="Order inbox")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        browser.close()
    assert Inventory.objects.get(pk="HPS-1406").available == initial_stock - 6
