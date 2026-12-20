"""Browser journeys on an isolated copy of the reviewer dataset."""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import connections
from django.utils import timezone
from playwright.sync_api import expect, sync_playwright

from o2c.erp.models import Customer, Inventory, SalesOrder
from o2c.jobs.models import FlowControl, Job
from o2c.workflow.models import AuditEvent, Email, Proposal


pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(os.getenv("O2C_BROWSER_TESTS") != "1", reason="Enable Chromium browser tests"),
]
ARCHIVE = Path(__file__).resolve().parents[1] / "docs/results/reviewer-demo.json.gz"


def in_db(operation):
    """Run synchronous ORM checks outside Playwright's event-loop thread."""
    def run():
        try:
            return operation()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as worker:
        return worker.submit(run).result()


@pytest.fixture
def desk(live_server, django_user_model, monkeypatch):
    # Exercise the normal retry transaction without waking an external queue.
    monkeypatch.setattr("o2c.jobs.services.wake_after_commit", lambda: None)
    call_command("import_pack", verbosity=0)
    call_command("install_demo", ARCHIVE, verbosity=0)
    for role, permission in (
        ("operator", "operate"), ("approver", "approve_price"), ("tester", "simulate_email")
    ):
        user = django_user_model.objects.create_user(role, password="browser-fixture")
        user.user_permissions.add(Permission.objects.get(codename=permission, content_type__app_label="workflow"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chromium", executable_path=os.getenv("O2C_BROWSER_BINARY"))
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        yield page, live_server.url
        browser.close()
        assert not errors


def login(page, origin, role="operator"):
    page.goto(origin + "/login/")
    page.get_by_label("Username").fill(role)
    page.get_by_label("Password").fill("browser-fixture")
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator("h1")).to_have_text("Email simulator" if role == "tester" else "Order inbox")


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def open_edit(page):
    page.get_by_role("link", name="Edit draft").click()
    expect(page.locator("h1")).to_have_text("Edit draft")


def test_review_to_release_survives_stale_second_tab(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E037/")
    p = in_db(lambda: Proposal.objects.get(source_email_id="E037"))
    initial = {sku: in_db(lambda: Inventory.objects.get(pk=sku).available) for sku in ("HPS-1502", "HPS-1407")}
    credit = in_db(lambda: Customer.objects.get(pk="C017").committed_credit)
    initial_orders = in_db(SalesOrder.objects.count)
    expect(button(page, "Approve and release")).to_have_count(0)
    open_edit(page)
    page.locator("fieldset").first.get_by_label("Quantity").fill("5")
    page.locator("fieldset").nth(1).get_by_label("Product").select_option("HPS-1407")
    for check in page.get_by_label("I verified and resolved the issues on this line.").all():
        check.check()
    button(page, "Save draft").click()
    expect(page.locator(".errorlist").first).to_be_visible()
    expect(page.locator("fieldset").nth(1).locator("[data-reference]")).to_have_text("$52.00/CS")
    expect(page.locator("[data-grand-total]")).to_have_text("$269.00")
    page.get_by_label("The customer confirmed", exact=False).check()
    page.get_by_label("Verification note").fill("Fixture buyer confirmed five cases of #8 bags and two cases of dinner napkins.")
    button(page, "Save draft").click()
    expect(page.get_by_text("Draft saved.", exact=False)).to_be_visible()
    page.reload()
    assert in_db(SalesOrder.objects.count) == initial_orders
    assert in_db(lambda: Customer.objects.get(pk="C017").committed_credit) == credit
    assert all(in_db(lambda: Inventory.objects.get(pk=sku).available) == qty for sku, qty in initial.items())
    second = page.context.new_page()
    second.goto(page.url)
    button(page, "Approve and release").click()
    expect(page.locator(".proposal .badge.released")).to_be_visible()
    button(second, "Approve and release").click()
    expect(second.locator(".proposal .badge.released")).to_be_visible()
    second.close()
    in_db(p.refresh_from_db)
    assert in_db(SalesOrder.objects.count) == initial_orders + 1
    assert in_db(lambda: AuditEvent.objects.filter(proposal=p, kind="order_released").count()) == 1
    assert in_db(lambda: Customer.objects.get(pk="C017").committed_credit) == credit + in_db(lambda: p.order.reserved_credit)
    for sku, qty in (("HPS-1502", 5), ("HPS-1407", 2)):
        assert in_db(lambda: Inventory.objects.get(pk=sku).available) == initial[sku] - qty
    page.locator(".release-record").get_by_text("2 order lines").click()
    expect(page.locator(".release-lines tbody tr")).to_have_count(2)
    page.get_by_text("Release details", exact=True).click()
    page.locator(".release-record a").click()
    expect(page.locator("h1")).to_have_text(p.order_id)
    page.locator(".plain-list a").click()
    expect(page.locator(".proposal .badge.released")).to_be_visible()


@pytest.mark.parametrize("email,action", [("E004", "revise"), ("E017", "cancel")])
def test_existing_order_review(desk, email, action):
    page, origin = desk
    login(page, origin)
    page.goto(origin + f"/emails/{email}/")
    p = in_db(lambda: Proposal.objects.select_related("target_order").get(source_email_id=email))
    order = p.target_order
    original = in_db(lambda: list(order.lines.order_by("line_no").values_list("product_id", "qty_ordered")))
    open_edit(page)
    page.get_by_label("I verified and resolved the open order issues.").check()
    page.get_by_label("Verification note").fill("Fixture operator verified the request against the original PO.")
    button(page, "Save draft").click()
    button(page, "Approve revision" if action == "revise" else "Approve cancellation").click()
    expect(page.locator(".proposal .badge.released")).to_be_visible()
    in_db(order.refresh_from_db)
    if action == "cancel":
        assert order.status == "CANCELLED"
    else:
        assert in_db(lambda: order.lines.get(product_id="HPS-1103").qty_ordered) == 25
        page.get_by_text("Undo revision", exact=True).click()
        page.get_by_label("Reason for reversing the revision").fill("Buyer reconfirmed the original PO.")
        button(page, "Check and reverse").click()
        expect(page.locator(".proposal .badge.reverted")).to_be_visible()
        assert in_db(lambda: list(order.lines.order_by("line_no").values_list("product_id", "qty_ordered"))) == original


def test_shortage_mail_receipt_report_and_rejection(desk):
    page, origin = desk
    login(page, origin)
    page.get_by_role("link", name="Mailbox", exact=True).click()
    page.get_by_label("Delivery status").select_option("outbox")
    page.get_by_label("Search notifications").fill("bayfront")
    button(page, "Filter").click()
    page.locator(".mail-list summary").click()
    expect(page.locator(".mail-body")).to_be_visible()
    page.get_by_role("link", name="Open case", exact=False).click()
    page.locator(".plain-list summary").first.click()
    page.get_by_text("Record verified stock receipt", exact=True).click()
    stock = in_db(lambda: Inventory.objects.get(pk="HPS-1405").on_hand)
    page.get_by_label("Unique supplier receipt line reference").fill("LOCAL-DOCK-1")
    page.get_by_label("Received product").select_option("HPS-1405")
    page.get_by_label("Quantity received").fill("15")
    page.get_by_label("Evidence", exact=True).fill("Verified local receiving fixture")
    button(page, "Save verified receipt").click()
    expect(page.locator(".proposal .badge.blocked")).to_be_visible()
    assert in_db(lambda: Inventory.objects.get(pk="HPS-1405").on_hand) == stock + 15
    page.get_by_text("Report a decision", exact=True).click()
    p = in_db(lambda: Proposal.objects.get(source_email_id="E008"))
    page.get_by_label("Affected proposal").select_option(str(p.pk))
    page.get_by_label("What went wrong?").fill("Test: confirm delivery terms before release.")
    button(page, "Report decision").click()
    expect(page.get_by_text("Decision reported for investigation.")).to_be_visible()
    page.get_by_text("Reject proposal", exact=True).click()
    page.get_by_label("Reason for rejection").fill("Fixture buyer declined a later shipment.")
    button(page, "Confirm rejection").click()
    expect(page.locator(".proposal .badge.rejected")).to_be_visible()
    in_db(p.refresh_from_db)
    assert not p.order_id
    page.get_by_role("link", name="Controls", exact=True).click()
    page.get_by_role("link", name="View reported decisions", exact=False).click()
    expect(page.get_by_label("Reported only")).to_be_checked()
    page.get_by_label("Search audit trail").fill("operator")
    button(page, "Filter").click()
    expect(page.locator(".timeline .event")).to_have_count(1)
    page.get_by_text("Event details").click()
    expect(page.get_by_text("Test: confirm delivery terms before release.")).to_be_visible()


def test_retry_and_supervised_pause_resume(desk):
    page, origin = desk
    pending = in_db(lambda: Email.objects.create(email_id="UI-PENDING", subject="Awaiting intake",
                                   sender="fixture@example.com", received_at=timezone.now()))
    job = in_db(lambda: Job.objects.create(kind="email", source=pending.pk, sequence=timezone.now(), state="parked", attempts=4))
    login(page, origin)
    page.get_by_role("link", name="1 awaiting intake", exact=True).click()
    page.get_by_role("link", name="UI-PENDING", exact=False).click()
    page.get_by_role("link", name="Open job controls").click()
    expect(page.get_by_text("Pause flow", exact=True)).to_have_count(0)
    page.get_by_role("link", name="UI-PENDING").click()
    page.get_by_role("link", name="Open job controls").click()
    button(page, "Retry job").click()
    in_db(job.refresh_from_db)
    assert job.state == "pending" and job.attempts == 0
    button(page, "Sign out").click()
    login(page, origin, role="approver")
    page.get_by_role("link", name="Controls", exact=True).click()
    for key in ("create", "revise", "cancel", "price"):
        flow = page.locator(".flow-list li").filter(has=page.locator(f'input[value="{key}"]'))
        flow.get_by_text("Pause flow").click()
        flow.get_by_label("Confirmed fault").fill("Fixture: pause pending regression.")
        button(flow, "Confirm pause").click()
        expect(flow.locator(".badge")).to_have_text("Paused")
        flow.get_by_text("Resume flow").click()
        flow.get_by_label("Fix and passing regression").fill("Fixture regression passed.")
        button(flow, "Confirm resume").click()
        expect(flow.locator(".badge")).to_have_text("Enabled")
        assert in_db(lambda: FlowControl.objects.get(pk=key).enabled)


def test_navigation_filters_and_keyboard_on_mobile(desk):
    page, origin = desk
    page.set_viewport_size({"width": 360, "height": 800})
    login(page, origin)
    for metric in ("Proposals to review", "Blocked proposals", "Released proposals", "Emails received"):
        page.locator(".metrics").get_by_role("link", name=metric, exact=False).click()
        expect(page.locator(".inbox-table tbody tr").first).to_be_visible()
    page.get_by_role("link", name="Next", exact=False).click()
    page.get_by_role("link", name="Previous", exact=False).click()
    page.get_by_label("Filter by status").select_option("review")
    page.locator("#search").fill("nothing-matches-this")
    button(page, "Filter").click()
    expect(page.get_by_role("heading", name="No matching emails")).to_be_visible()
    page.get_by_role("link", name="Clear", exact=True).click()
    page.locator("#search").fill("E037")
    page.locator("#search").press("Enter")
    page.locator(".row-link").click()
    page.get_by_role("link", name="Decision history", exact=False).click()
    page.get_by_role("link", name="Read email E037").click()
    expect(page.locator("#source-E037")).to_be_in_viewport()
    page.get_by_role("link", name="Source messages", exact=False).click()
    page.get_by_text("Source evidence", exact=True).focus()
    page.keyboard.press("Enter")
    expect(page.locator(".evidence")).to_have_attribute("open", "")
    page.get_by_text("Supporting text", exact=True).click()
    expect(page.locator(".interpretation blockquote")).to_be_visible()
    open_edit(page)
    page.get_by_label("Customer PO").fill("DO-NOT-SAVE")
    page.get_by_role("link", name="Cancel", exact=True).click()
    assert in_db(lambda: Proposal.objects.get(source_email_id="E037")).customer_po != "DO-NOT-SAVE"
    page.locator(".back").click()
    page.get_by_role("navigation", name="Main navigation").get_by_role("link", name="Audit").click()
    page.get_by_role("link", name="Next", exact=False).click()
    page.get_by_role("link", name="Previous", exact=False).click()
    page.get_by_label("Reported only").check()
    button(page, "Filter").click()
    expect(page.get_by_role("heading", name="No matching events")).to_be_visible()
    page.get_by_role("link", name="Mailbox").click()
    page.get_by_label("Delivery status").select_option("all")
    page.get_by_label("Search notifications").fill("nobody-wrote-this")
    button(page, "Filter").click()
    expect(page.get_by_role("heading", name="No matching messages")).to_be_visible()


def test_login_validation_skip_link_and_filters(desk):
    page, origin = desk
    page.goto(origin + "/")
    expect(page.locator(".login-form")).to_be_visible()
    page.get_by_label("Username").fill("operator")
    page.get_by_label("Password").fill("incorrect-fixture-password")
    button(page, "Sign in").click()
    expect(page.get_by_role("alert")).to_be_visible()
    login(page, origin)
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Skip to content")).to_be_focused()
    page.keyboard.press("Enter")
    assert page.url.endswith("#main")
    for state in page.locator("#filter option").evaluate_all("options => options.map(o => o.value)"):
        page.get_by_label("Filter by status").select_option(state)
        button(page, "Filter").click()
        expect(page.get_by_label("Filter by status")).to_have_value(state)
        assert page.locator(".inbox-table tbody tr, .empty h3").count() > 0
    page.get_by_role("link", name="Harbor Point Supply Co., order inbox").click()
    expect(page.get_by_label("Filter by status")).to_have_value("")
    button(page, "Sign out").click()
    page.goto(origin + "/controls/")
    expect(page.locator(".login-form")).to_be_visible()


def test_edit_replaces_obsolete_price_reference(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E037/")
    open_edit(page)
    row = page.locator("fieldset").first
    price = row.locator("[data-reference]")
    total = row.locator("[data-line-total]")
    product = row.get_by_label("Product")
    pack = row.locator("[data-pack]")
    expect(price).to_have_text("$33.00/CS")
    expect(pack).to_have_text("500 bags")
    row.get_by_label("Quantity").fill("2")
    expect(total).to_have_text("$66.00")
    product.select_option("HPS-1407")
    expect(price).to_have_text("$52.00/CS")
    expect(pack).to_have_text("3000 napkins")
    expect(row).not_to_contain_text("500 bags")
    expect(total).to_have_text("$104.00")
    product.select_option("HPS-1409")
    expect(price).to_have_text("$39.00/EA")
    expect(pack).to_have_text("1 roll")
    expect(total).to_have_text("$78.00")
    page.locator("#id_customer").select_option("")
    expect(price).to_have_text("Select a customer")
    expect(total).to_have_text("Pending")
    page.locator("#id_customer").select_option("C017")
    expect(price).to_have_text("$39.00/EA")
    product.select_option("")
    expect(price).to_have_text("Select a product")
    expect(total).to_have_text("Pending")
    page.route("**/reference-price/?*", lambda route: route.abort())
    product.select_option("HPS-1407")
    expect(price).to_contain_text("Price unavailable")
    expect(pack).to_have_text("—")
    expect(total).to_have_text("Pending")


def test_late_price_response_cannot_replace_the_last_selection(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E037/")
    open_edit(page)
    row = page.locator("fieldset").first
    row.get_by_label("Quantity").fill("2")
    # Hold a completed response so it can still arrive after the browser cancels its request.
    page.evaluate("""() => {
        const originalFetch = window.fetch.bind(window);
        window.fetch = async (url, options) => {
            const response = await originalFetch(url, options);
            if (url.includes('HPS-1407')) {
                const payload = await response.json();
                await new Promise(resolve => window.releaseOld = resolve);
                return {ok: response.ok, json: async () => payload};
            }
            return response;
        };
    }""")
    sku = row.get_by_label("Product")
    sku.select_option("HPS-1407")
    page.wait_for_function("typeof window.releaseOld === 'function'")
    expect(row.locator("[data-reference]")).to_have_text("Checking…")
    expect(row.locator("[data-pack]")).to_have_text("—")
    expect(row.locator("[data-line-total]")).to_have_text("Pending")
    sku.select_option("HPS-1409")
    expect(row.locator("[data-reference]")).to_have_text("$39.00/EA")
    page.evaluate("window.releaseOld()")
    expect(row.locator("[data-reference]")).to_have_text("$39.00/EA")
    expect(row.locator("[data-pack]")).to_have_text("1 roll")
    expect(row.locator("[data-line-total]")).to_have_text("$78.00")


def test_edit_reprices_customer_contract_and_preserves_proposed_price(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E014/")
    open_edit(page)
    row = page.locator("fieldset").first
    row.get_by_label("Product").select_option("HPS-1401")
    price = row.locator("[data-reference]")
    expect(price).to_have_text("Select a customer")
    page.locator("#id_customer").select_option("C001")
    expect(price).to_have_text("$59.00/CS")
    expect(row.locator("[data-line-total]")).to_have_text("$295.00")
    row.get_by_label("Proposed unit price").fill("53")
    page.locator("#id_customer").select_option("C017")
    expect(price).to_have_text("$64.00/CS")
    expect(row.locator("[data-line-total]")).to_have_text("$265.00")
    row.get_by_label("Proposed unit price").clear()
    expect(row.locator("[data-line-total]")).to_have_text("$320.00")


def test_search_audit_by_displayed_event_name(desk):
    page, origin = desk
    login(page, origin)
    page.get_by_role("link", name="Audit", exact=True).click()
    matches = []
    for query in ("order_released", "Order released", "  ORDER   Released  "):
        page.get_by_label("Search audit trail").fill(query)
        button(page, "Filter").click()
        expect(page.locator(".event-line strong").first).to_have_text("Order released")
        matches.append(page.locator(".release-record .id-link").all_text_contents())
    assert len(matches[0]) == 12
    assert matches[0] == matches[1] == matches[2]


def test_order_case_fits_phone_width(desk):
    page, origin = desk
    page.set_viewport_size({"width": 360, "height": 800})
    login(page, origin)
    for number in range(1, 41):
        page.goto(origin + f"/emails/E{number:03d}/")
        expect(page.locator(".case-hero")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), page.url
        assert page.locator(".proposal-head .badge").evaluate_all(
            "badges => badges.every(b => b.getBoundingClientRect().right <= innerWidth)"
        ), page.url


def test_case_title_and_unverified_units_use_buyer_evidence(desk):
    page, origin = desk
    login(page, origin)
    page.locator("#search").fill("E037")
    button(page, "Filter").click()
    title = "Maple Leaf Bakery — Kraft bags #8 and napkins"
    page.get_by_role("link", name=title).click()
    expect(page.locator("h1")).to_have_text(title)
    expect(page.locator("#source-E037 h3")).to_have_text("more")
    bags, napkins = page.locator(".lines tbody tr").all()
    expect(bags).to_contain_text("5 requested")
    expect(bags).to_contain_text("Unit unconfirmed")
    expect(bags).to_contain_text("Each case of HPS-1502 contains 500 bags.")
    expect(bags).to_contain_text("per case")
    expect(napkins).to_contain_text("Suggested SKU · HPS-1407")
    expect(napkins).to_contain_text("2 cases")
    expect(button(page, "Approve and release")).to_have_count(0)
    open_edit(page)
    expect(page.locator("fieldset").first.get_by_label("Quantity")).to_have_value("")
    expect(page.locator("fieldset").last.get_by_label("Product")).to_have_value("")
    for box in page.get_by_label("I verified and resolved the issues on this line.").all():
        box.check()
    page.get_by_label("Verification note").fill("Simulated incomplete review")
    button(page, "Save draft").click()
    expect(page.get_by_text("Enter the confirmed quantity in ERP selling units.")).to_be_visible()
    expect(page.get_by_text("Select a SKU before resolving this line.")).to_be_visible()
    assert in_db(lambda: Proposal.objects.get(source_email_id="E037").version) == 1


def viewport_check(page, widths=(1280, 768, 390, 360, 320)):
    for width in widths:
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), (page.url, width)


def test_maria_comparison_question_reply_and_release(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E036/")
    expect(page.locator(".comparison .varies")).to_contain_text("Dinner Napkins")
    expect(page.locator(".comparison .varies")).to_contain_text("4 CS")
    expect(page.locator(".comparison a", has_text="SO-HP-")).to_have_count(0)
    viewport_check(page)
    page.get_by_role("link", name="Use SO-24053 as draft").click()
    expect(page.locator("[data-grand-total]")).to_have_text("$1,210.00")
    page.get_by_role("link", name="Cancel", exact=True).click()
    page.get_by_text("Request clarification", exact=True).click()
    question = page.get_by_label("Question for the buyer")
    for term in ["Maria", "SO-24053", "SO-24054", "4 CS", "Friday", "10 CS"]:
        expect(question).to_have_value(re.compile(term))
    question.fill(question.input_value() + "\nPlease confirm Pier Street.")
    button(page, "Send question").click()
    expect(page.get_by_text("Awaiting reply", exact=True)).to_be_visible()
    page.get_by_role("link", name="View conversation").click()
    expect(page.locator(".exchange")).to_be_in_viewport()
    page.goto(origin + "/")
    page.locator(".inbox-shortcuts").get_by_role("link", name="Awaiting reply 1").click()
    expect(page.locator(".inbox-table tbody tr")).to_have_count(1)
    page.locator(".row-link").click()
    expect(page.get_by_role("link", name="Edit draft")).to_have_count(0)
    in_db(lambda: call_command("drain_jobs"))
    page.get_by_role("link", name="View delivery").click()
    expect(page.locator(".mail-body")).to_contain_text("Please confirm Pier Street.")
    expect(page.locator("textarea")).to_have_count(0)
    buyer = page.context.browser.new_page()
    login(buyer, origin, "tester")
    buyer.get_by_role("link", name=re.compile("Reply as a customer")).click()
    expect(buyer.locator(".mail-body")).to_contain_text("Please confirm Pier Street.")
    buyer.get_by_label("Simulate reply from maria").fill("Repeat SO-24054, please.")
    viewport_check(buyer)
    button(buyer, "Send simulated reply").click()
    expect(buyer.locator(".answer")).to_contain_text("Repeat SO-24054")
    expect(buyer.locator("textarea")).to_have_count(0)
    buyer.close()
    page.reload()
    expect(page.locator(".answer")).to_contain_text("Repeat SO-24054")
    in_db(lambda: call_command("drain_jobs"))
    page.goto(origin + "/")
    page.locator(".inbox-shortcuts").get_by_role("link", name="Reply received 1").click()
    expect(page.locator(".inbox-table tbody tr")).to_have_count(1)
    page.locator(".row-link").click()
    expect(page.locator(".exchange")).to_contain_text("Agent check")
    page.get_by_role("link", name="Review reply and draft").click()
    expect(page.locator("fieldset")).to_have_count(4)
    expect(page.locator("[data-grand-total]")).to_have_text("$1,418.00")
    viewport_check(page)
    page.get_by_label("I verified and resolved the open order issues.").check()
    page.get_by_label("The customer confirmed").check()
    page.get_by_label("Verification note").fill("Maria confirmed SO-24054 for Friday at Pier Street.")
    button(page, "Apply to draft").click()
    expect(button(page, "Approve and release")).to_be_visible()
    assert in_db(SalesOrder.objects.count) == 21
    button(page, "Approve and release").click()
    expect(page.locator(".release-total")).to_contain_text("$1,418.00")
    assert in_db(SalesOrder.objects.count) == 22
    assert in_db(lambda: Inventory.objects.get(pk="HPS-1407").available) == 16
    assert in_db(lambda: SalesOrder.objects.get(pk="SO-24054").status) == "SHIPPED"
    assert in_db(lambda: Customer.objects.get(pk="C001").committed_credit) == 672 + 1418
    assert in_db(Email.objects.count) == 40


def test_missing_po_can_add_and_remove_lines_without_blank_approval(desk):
    page, origin = desk
    login(page, origin)
    page.goto(origin + "/emails/E023/")
    open_edit(page)
    page.get_by_label("I verified and resolved the open order issues.").check()
    page.get_by_label("Verification note").fill("Received the buyer's confirmation.")
    button(page, "Save draft").click()
    expect(page.locator(".errorlist")).to_contain_text("Add the confirmed items")
    for sku in ("HPS-1407", "HPS-1408"):
        button(page, "+ Add product").click()
        page.locator("fieldset").last.get_by_label("Product").select_option(sku)
        page.locator("fieldset").last.get_by_label("Quantity").fill("2")
    expect(page.locator("[data-grand-total]")).to_have_text("$194.00")
    page.get_by_label("The customer confirmed").check()
    button(page, "Save draft").click()
    expect(page.locator(".lines tbody tr")).to_have_count(2)
    open_edit(page)
    page.locator("fieldset").first.get_by_label("Remove from draft").check()
    expect(page.locator("[data-grand-total]")).to_have_text("$90.00")
    page.get_by_label("The customer confirmed").check()
    page.get_by_label("Verification note").fill("Buyer removed the napkins from the confirmed PO.")
    button(page, "Save draft").click()
    expect(page.locator(".lines tbody tr")).to_have_count(1)
    button(page, "Approve and release").click()
    expect(page.locator(".release-total")).to_contain_text("$90.00")


def test_every_source_and_review_path_fits_desk_tablet_and_phone(desk):
    page, origin = desk
    login(page, origin)
    links = set()
    for i in range(1, 41):
        response = page.goto(origin + f"/emails/E{i:03d}/")
        assert response.ok
        expect(page.locator("#history .event").first).to_be_visible()
        expect(page.locator(f"#source-E{i:03d}")).to_have_count(1)
        for card in page.locator(".proposal").all():
            if card.get_by_role("link", name="Edit draft").count():
                expect(card.locator(".next-step")).to_be_visible()
                expect(card.get_by_text("Reject proposal", exact=True)).to_be_visible()
        links.update(page.locator("a[href*='/orders/'], a[href*='/edit/']").evaluate_all("els => els.map(a=>a.href)"))
        page.locator("details").evaluate_all("els => els.forEach(d => d.open = true)")
        viewport_check(page)
    for link in sorted(links):
        assert page.goto(link).ok
        viewport_check(page)
    for path in ("/", "/pricing/", "/mailbox/?state=all", "/activity/", "/controls/"):
        assert page.goto(origin + path).ok
        viewport_check(page)

def test_tester_email_templates_and_new_message(desk):
    page, origin = desk
    login(page, origin, "tester")
    viewport_check(page)
    expect(page.get_by_role("link", name="Order inbox")).to_have_count(0)
    page.get_by_role("link", name="Browse example emails", exact=False).click()
    expect(page.locator(".mail-list li")).to_have_count(20)
    viewport_check(page)
    page.get_by_label("Search customer emails").fill("E036")
    button(page, "Filter").click()
    expect(page.locator(".mail-body")).to_contain_text("usual takeout order")
    page.get_by_role("link", name="Use as template").click()
    expect(page.get_by_label("From:", exact=True)).to_have_value("maria@bluefinbistro.example")
    expect(page.locator(".sender-address")).to_have_text("maria@bluefinbistro.example")
    expect(page.get_by_label("Subject")).to_have_value("The usual please")
    viewport_check(page)
    page.get_by_label("Subject").fill("Pier Street test")
    page.get_by_label("Message:", exact=True).fill("Please send 2 cases of HPS-1407 to Pier Street.")
    button(page, "Send test email").click()
    expect(page.locator(".flash")).to_contain_text("Email sent")
    expect(page.locator(".mail-list")).to_contain_text("Test · Pending")
    viewport_check(page)
    page.get_by_role("link", name="Buyer inbox", exact=True).click()
    page.get_by_role("link", name="Sent test emails", exact=False).click()
    expect(page.locator(".mail-list li")).to_have_count(1)
    page.get_by_role("link", name="New email", exact=True).click()
    expect(page.get_by_label("Subject")).to_have_value("")
    page.get_by_role("link", name="Cancel").click()
    button(page, "Sign out").click()
    login(page, origin)
    page.goto(origin + "/?state=tests")
    expect(page.locator(".inbox-table tr td").first).to_contain_text("Pier Street test")
    viewport_check(page)
    page.locator(".row-link").click()
    expect(page.locator(".source")).to_contain_text("Test email")
    viewport_check(page)
    assert in_db(lambda: Email.objects.get(pk="E036").subject) == "The usual please"


def test_compact_tables_and_inbox_navigation(desk):
    page, origin = desk
    login(page, origin)
    expect(page.locator(".primary [aria-current=page]")).to_have_text("Order inbox")
    page.locator(".review-metric").click()
    expect(page.locator(".review-metric")).to_have_attribute("aria-current", "page")
    for path in ("/", "/pricing/", "/orders/SO-24054/", "/activity/"):
        page.goto(origin + path)
        if path == "/activity/":
            page.locator(".release-section summary").first.click()
        table = page.locator(".table-scroll:visible").first
        expect(table).to_be_visible()
        for width in (1280, 768, 651, 561, 390, 320):
            page.set_viewport_size({"width": width, "height": 820})
            assert table.evaluate("el => el.scrollWidth <= el.clientWidth + 1"), (path, width)
            assert page.locator(".primary").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
