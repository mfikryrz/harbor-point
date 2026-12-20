"""Access checks and simulated customer submissions against the real intake/ERP boundary."""

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.urls import reverse

from evals.reconcile import inspect_database
from o2c.agent.pipeline import process_email
from o2c.agent.provider import StaticProvider
from o2c.erp.models import Inventory, SalesOrder
from o2c.jobs.models import Job
from o2c.jobs.services import discover_jobs, run_job
from o2c.workflow import clarifications, services, simulation
from o2c.workflow.commands import can_operate, can_simulate
from o2c.workflow.models import Email

pytestmark = pytest.mark.django_db


@pytest.fixture
def roles(monkeypatch):
    for role in ("operator", "approver", "tester"):
        monkeypatch.setenv(f"O2C_{role.upper()}_PASSWORD", "fixture-" + role)
    call_command("bootstrap_users")
    call_command("import_pack")
    return {user.username: user for user in get_user_model().objects.all()}


def sample():
    source = Email.objects.get(pk="E001")
    return dict(token=uuid4(), subject=source.subject, sender=source.sender, body=source.body)


def test_separate_permissions_and_safe_redirects(roles, client, monkeypatch):
    tester = roles["tester"]
    assert can_simulate(tester) and not can_operate(tester)
    assert client.get("/tester/").url == "/login/?next=/tester/"
    assert b"Use your tester account" in client.get("/tester/", follow=True).content
    monkeypatch.setenv("O2C_TESTER_PASSWORD", "ignored-on-redeploy")
    call_command("bootstrap_users")
    for name in ("operator", "approver"):
        user = roles[name]
        assert not can_simulate(user)
        client.force_login(user)
        for url in ("/tester/", "/tester/new/", "/tester/emails/"):
            assert client.get(url).status_code == 403
        assert b"private window" in client.get("/tester/").content
        assert client.post("/tester/new/", sample()).status_code == 403
        assert client.post("/tester/deliveries/1/reply/").status_code == 403
        assert client.post("/mailbox/1/reply/").status_code == 404
        with pytest.raises(services.LedgerError, match="tester"):
            simulation.submit(user, **sample())
        with pytest.raises(services.LedgerError, match="simulator"):
            clarifications.receive(1, user, "hello")
        client.logout()
    assert (
        client.post("/login/", {"username": "tester", "password": "fixture-tester", "next": "/controls/"}).url
        == "/tester/"
    )
    assert client.get("/").url == "/tester/"
    for path in ("/mailbox/", "/pricing/", "/controls/", "/activity/", "/emails/E001/", "/cases/1/"):
        assert client.get(path).status_code == 403
    for path in ("/proposals/1/release/", "/proposals/1/question/", "/proposals/1/edit/"):
        assert client.post(path).status_code == 403
    assert client.get("/tester/deliveries/1/reply/").status_code == 405
    assert client.post("/tester/deliveries/1/reply/").status_code == 404
    assert Email.objects.count() == 40
    tester.user_permissions.add(
        Permission.objects.get(codename="operate", content_type__app_label="workflow")
    )
    assert client.get("/tester/").status_code == 403


def test_submission_is_idempotent_and_does_not_accept_external_senders(roles, client, monkeypatch):
    client.force_login(roles["tester"])
    wakes = []
    monkeypatch.setattr(simulation, "wake_after_commit", lambda: wakes.append(True))
    data = sample()
    url = reverse("console:tester_compose")
    for updates in (
        {"sender": "person@invalid.com"},
        {"sender": "nobody@unknown.example"},
        {"subject": "a\nb"},
        {"token": ""},
        {"body": "   "},
        {"body": "a" * 6001},
    ):
        response = client.post(url, {**data, **updates})
        assert response.context["form"].errors
    assert not wakes
    data.update(subject="<script>no()</script>", recipient="other@invalid.com", simulated_by="operator")
    first = client.post(url, data)
    assert client.post(url, data).url == first.url
    assert client.post(url, {**data, "body": "new content"}).context["form"].errors
    assert wakes == [True]
    row = Email.objects.exclude(simulated_by="").get()
    assert row.recipient == simulation.INBOX and row.simulated_by == "tester"
    assert row.business_date == Email.objects.get(pk="E001").business_date
    assert row.sender_name == "Maria Lopez"
    assert row.status == "pending" and not row.case_id
    library = client.get(first.url).content.decode()
    assert "&lt;script&gt;no()" in library and "<script>no()" not in library
    assert client.get("/tester/emails/?state=pack").context["entries"].paginator.count == 40
    assert client.get("/tester/emails/?state=tests").context["entries"].paginator.count == 1
    assert client.get("/tester/new/?copy=unknown").status_code == 404


def test_clean_test_order_requires_operator_even_if_the_agent_would_release(roles, client):
    original = Email.objects.get(pk="E001")
    email, created = simulation.submit(roles["tester"], **sample())
    assert created
    template = {
        "intent": "order",
        "destination": "Pier Street",
        "customer_po": None,
        "order_number": None,
        "requested_date": "2026-11-05",
        "history_reference": "none",
        "mentions_attachment": False,
        "evidence": "Please send the following to Pier Street:",
        "items": [
            {
                "description": sku,
                "explicit_sku": sku,
                "quantity": qty,
                "unit": "unspecified",
                "requested_unit_price": None,
                "change": "set",
                "evidence": f"{sku}  x {qty}",
            }
            for sku, qty in [("HPS-1408", 4), ("HPS-1402", 6), ("HPS-1502", 2)]
        ],
    }
    inventory = list(Inventory.objects.order_by("pk").values())
    count = SalesOrder.objects.count()
    discover_jobs()
    job = Job.objects.get(kind="email", source=email.pk)
    # Preserve the other 40 rows. Process just this new customer's email.
    Job.objects.exclude(pk=job.pk).update(state="done")
    provider = StaticProvider({"requests": [template]})
    assert run_job(job.pk, email_processor=lambda key: process_email(key, provider=provider)) == "done"
    email.refresh_from_db()
    proposal = email.proposals.get()
    assert proposal.status == "review" and not proposal.reasons and not proposal.order_id
    assert not proposal.lines.exclude(issues=[]).exists()
    assert original.subject == email.subject and email.status == "processed"
    checks = inspect_database()
    assert checks["processed_emails"] == 0 and checks["processed_test_emails"] == 1
    assert SalesOrder.objects.count() == count
    assert list(Inventory.objects.order_by("pk").values()) == inventory
    client.force_login(roles["operator"])
    case_html = client.get(f"/cases/{email.case_id}/").content.decode()
    assert "Test email from tester" in case_html
    assert f'id="source-{email.pk}"' in case_html
    assert client.get("/?state=tests").context["entries"].paginator.count == 1
    proposal.status = "draft"
    proposal.save()
    for actor in (None, roles["tester"]):
        with pytest.raises(services.LedgerError):
            services.release(proposal.pk, proposal.version, actor)
    assert SalesOrder.objects.count() == count
    services.release(proposal.pk, proposal.version, roles["operator"])
    assert SalesOrder.objects.count() == count + 1
