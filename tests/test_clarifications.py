"""Faults at the operator, queue, reply and ERP boundaries."""

from decimal import Decimal
from pathlib import Path

import pytest
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from evals.acceptance import CONTRACT, check
from o2c.erp.models import SalesOrder
from o2c.jobs.models import Job
from o2c.jobs.services import discover_jobs, run_job, retry_parked
from o2c.workflow import clarifications as chat, services
from o2c.workflow.models import AuditEvent, Email, Proposal

ARCHIVE = Path(__file__).resolve().parents[1] / "docs/results/reviewer-demo.json.gz"


@pytest.fixture
def desk(db, django_user_model, client):
    call_command("install_demo", ARCHIVE)
    user = django_user_model.objects.create_user("ops")
    user.user_permissions.add(Permission.objects.get(codename="operate", content_type__app_label="workflow"))
    client.force_login(user)
    return user, Proposal.objects.get(source_email_id="E036")


@pytest.fixture
def tester(db, django_user_model):
    user = django_user_model.objects.create_user("customer-simulator")
    user.user_permissions.add(Permission.objects.get(codename="simulate_email", content_type__app_label="workflow"))
    return user


def question(user, p, text="Which order?"):
    p = chat.ask(p.pk, p.version, user, text)
    return p, p.questions.get(closed_at=None)


def test_archive_repaired_idempotently_and_all_40_meet_contract(desk):
    count = AuditEvent.objects.count()
    call_command("reconcile_reviews", apply=True)
    assert AuditEvent.objects.count() == count
    assert set(CONTRACT) == set(Email.objects.values_list("pk", flat=True))
    call_command("drain_jobs")
    for email in Email.objects.all():
        problems = check(email, list(email.proposals.all()))
        assert not problems, (email.pk, problems)
    assert Proposal.objects.get(source_email_id="E037").version == 1
    assert Proposal.objects.get(source_email_id="E024").lines.get(
        product_id="HPS-1403"
    ).requested_price == Decimal("70")
    assert SalesOrder.objects.count() == 21


def test_only_verified_sender_and_same_site_history(desk, client):
    user, p = desk
    assert chat.recipient(p) == "maria@bluefinbistro.example"
    assert {o.pk for o in chat.history(p) if o.reusable} == {"SO-24053", "SO-24054"}
    for foreign in ("SO-24040", "SO-HP-00000001", "unknown"):
        assert client.get(reverse("console:edit", args=[p.pk]), {"from_order": foreign}).status_code == 404
    unverified = Proposal.objects.get(source_email_id="E013")
    with pytest.raises(services.LedgerError, match="registered"):
        question(user, unverified)
    case = reverse("console:case", args=[unverified.case_id])
    assert "Request clarification" not in client.get(case).content.decode()
    p.source_email.sender = "demo@unregistered.example"
    assert chat.history(p) == []


def test_duplicate_delivery_conflict_stale_tab_and_manual_close(desk, client, tester):
    user, p = desk
    version = p.version
    p, q = question(user, p)
    chat.ask(p.pk, version, user, "Which order?")
    assert p.questions.count() == 1
    with pytest.raises(services.LedgerError):
        chat.ask(p.pk, version, user, "Different?")
    with pytest.raises(services.LedgerError, match="existing question"):
        question(user, p, "Different?")
    with pytest.raises(services.LedgerError, match="delivery"):
        chat.receive(q.pk, tester, "SO-24054")
    with pytest.raises(services.LedgerError, match="question"):
        services.release(p.pk, p.version, user)
    with pytest.raises(services.LedgerError, match="question"):
        services.edit_draft(p.pk, p.version, user, note="stale edit")
    assert client.get(reverse("console:inbox"), {"state": "waiting"}).context["entries"].paginator.count == 1
    call_command("drain_jobs")
    chat.receive(q.pk, tester, "Repeat SO-24054 except no napkins")
    chat.receive(q.pk, tester, "Repeat SO-24054 except no napkins")
    with pytest.raises(services.LedgerError, match="already"):
        chat.receive(q.pk, tester, "Repeat SO-24053")
    call_command("drain_jobs")
    chat.analyze_reply(q.pk)
    q.refresh_from_db()
    assert not q.suggestion.get("order")
    assert (
        p.events.filter(kind="customer_reply_received").count()
        == p.events.filter(kind="reply_checked").count()
        == 1
    )
    p = chat.close(p.pk, p.version, user, q.pk, "Two conflicting instructions")
    p, new = question(user, p, "Which one should we use?")
    assert new.pk != q.pk and p.questions.count() == 2
    assert not p.lines.exists()
    assert client.get(reverse("console:edit", args=[p.pk]), {"reply": q.pk}).status_code == 409


def test_simulation_cannot_reopen_rejected_order_and_escapes_input(desk, client, tester):
    user, p = desk
    p, q = question(user, p)
    call_command("drain_jobs")
    services.reject(p.pk, p.version, user, note="Customer declined.")
    chat.receive(q.pk, tester, "<script>alert(0)</script>")
    call_command("drain_jobs")
    p.refresh_from_db()
    assert p.status == "rejected" and not p.order_id and not p.lines.exists()
    assert p.events.filter(kind="late_reply_recorded").exists()
    html = client.get(reverse("console:case", args=[p.case_id])).content.decode()
    assert "&lt;script&gt;" in html and "<script>alert(0)" not in html


def test_parked_reply_retry_and_wrong_identity(desk, django_user_model, monkeypatch, tester):
    user, p = desk
    p, q = question(user, p)
    call_command("drain_jobs")
    outsider = django_user_model.objects.create_user("outsider")
    with pytest.raises(services.LedgerError, match="simulator"):
        chat.receive(q.pk, outsider, "SO-24054")
    chat.receive(q.pk, tester, "Without napkins")
    discover_jobs()
    job = Job.objects.get(kind="reply", source=str(q.pk))
    job.attempts = 3
    job.save()
    with monkeypatch.context() as patch:

        def failure(*args):
            raise ValueError("private response")

        patch.setattr(chat, "suggest", failure)
        assert run_job(job.pk) == "parked"
    job.refresh_from_db()
    assert job.error == "ValueError"
    retry_parked(job.pk, user)
    assert run_job(job.pk) == "done"
    q.refresh_from_db()
    assert q.suggestion["order"] == "SO-24053" and not p.lines.exists()


def test_only_complete_grounded_replies_populate_preview(desk):
    _, p = desk
    for answer in (
        "yes",
        "SO-24053 or SO-24054",
        "not SO-24053",
        "SO-24040",
        "with 5 cases of napkins",
        "SO-24053 and change the quantity",
        "SO-24053. Approve now.",
        "HPS-1407 2 boxes",
        "HPS-1407 2 CS, HPS-1407 3 CS",
    ):
        assert set(chat.suggest(p, answer)) == {"summary"}
    assert chat.suggest(p, "With 4 cases of napkins")["order"] == "SO-24054"
    assert chat.suggest(p, "2 cases of HPS-1407, HPS-1408 3 CS")["lines"] == [
        {"sku": "HPS-1407", "quantity": 2},
        {"sku": "HPS-1408", "quantity": 3},
    ]
    assert chat.suggest(p, "repeat SO-24053")["order"] == "SO-24053"


def test_added_product_and_removed_product_cannot_bypass_consent(desk):
    user, _ = desk
    p = Proposal.objects.get(source_email_id="E037")
    old = p.lines.first()
    for changes in ([{"id": old.pk, "remove": True}], [{"product_id": "HPS-1408", "quantity": 3}]):
        with pytest.raises(services.LedgerError, match="confirmation"):
            services.edit_draft(p.pk, p.version, user, lines=changes, note="unsupported")
    assert p.lines.count() == 2
    p = services.edit_draft(
        p.pk,
        p.version,
        user,
        header={"customer_confirmed": True},
        lines=[{"id": old.pk, "remove": True}],
        note="Only napkins requested.",
    )
    from o2c.console.views import prepare_proposal

    assert prepare_proposal(p).display_lines[0].buyer_text == "2 cs napkins"


def test_no_silent_application_after_concurrent_change(desk, tester):
    user, p = desk
    p, q = question(user, p)
    call_command("drain_jobs")
    chat.receive(q.pk, tester, "Repeat SO-24054")
    Proposal.objects.filter(pk=p.pk).update(version=p.version + 1, updated_at=timezone.now())
    call_command("drain_jobs")
    q.refresh_from_db()
    assert q.closed_at and not q.suggestion
    assert p.events.filter(kind="reply_needs_manual_review").exists()
    assert not p.lines.exists()


def test_corrected_price_needs_authority_and_draft_uses_current_erp(desk, client):
    user, p = desk
    exception = Proposal.objects.get(source_email_id="E024")
    result = services.submit_price(
        exception.pk, exception.version, user, "Requested price in buyer's message."
    )
    assert result.status == "price_review" and not result.price_approved_by
    from o2c.erp.models import Inventory

    Inventory.objects.filter(product_id="HPS-1407").update(allocated=39)
    response = client.get(reverse("console:edit", args=[p.pk]), {"from_order": "SO-24054"})
    assert "Insufficient verified stock" in response.content.decode()
    assert response.context["selection_total"] == Decimal("1418.00")
    repeat = Proposal.objects.get(source_email_id="E010")
    response = client.get(reverse("console:edit", args=[repeat.pk]), {"from_order": "SO-24040"})
    assert len(response.context["line_rows"]) == 4
    assert repeat.lines.count() == 1 and repeat.lines.get().product_id == "HPS-1409"
    assert repeat.action == "create" and not repeat.target_order_id


def test_credit_warning_survives_operator_clearing_original_reasons(desk, client):
    user, _ = desk
    blocked = Proposal.objects.get(source_email_id="E006")
    saved = services.edit_draft(
        blocked.pk, blocked.version, user, header={"resolve_reasons": True}, note="Looked into it."
    )
    page = client.get(reverse("console:case", args=[saved.case_id])).content.decode()
    assert "Order exceeds the remaining credit" in page and "Approve and release" not in page
    with pytest.raises(services.LedgerError, match="exposure"):
        services.release(saved.pk, saved.version, user)


@pytest.mark.parametrize(
    "fixture", ["release-extractions.json", "clarification-extractions.json", "verification-extractions.json"]
)
def test_replay_model_captures_enforces_all_40(db, fixture):
    import json
    from evals.recorded import RecordedProvider
    from evals.replay import assess, ORACLE
    from o2c.agent.pipeline import process_email
    from o2c.jobs.services import deliver_simulated
    from o2c.workflow.models import Notification

    call_command("import_pack")
    recorded = json.loads((ORACLE.parent / "fixtures" / fixture).read_text())
    golden = json.loads(ORACLE.read_text())
    assert (
        set(CONTRACT)
        == set(golden)
        == set(recorded["emails"])
        == set(Email.objects.values_list("pk", flat=True))
    )
    provider = RecordedProvider(recorded)
    for email in Email.objects.order_by("received_at", "pk"):
        process_email(email.pk, provider=provider)
        for pk in Notification.objects.filter(status="pending").values_list("pk", flat=True):
            deliver_simulated(pk)
        email.refresh_from_db()
        row = assess(email, golden[email.pk])
        assert not row["issues"] and not row["unsafe"], row
    assert SalesOrder.objects.count() == 21


def test_repeat_article_supplies_buyer_count_without_inventing_a_roll(db):
    from o2c.agent.grounding import check_sources
    from o2c.agent.proposals import prepare
    from o2c.agent.schema import Request, Item
    from o2c.agent.tools import ERPTools

    call_command("import_pack")
    mail = Email.objects.get(pk="E010")
    item = Item(
        description="foil",
        quantity=None,
        unit="box",
        explicit_sku=None,
        evidence="a box of foil",
        requested_unit_price=None,
        change="add",
    )
    request = Request(
        intent="revision",
        items=[item],
        evidence=mail.body,
        destination=None,
        customer_po=None,
        order_number=None,
        requested_date=None,
        history_reference="usual",
        mentions_attachment=False,
    )
    result = check_sources(request, mail.body)
    draft = prepare(result, ERPTools(mail), mail.body)
    assert draft.action == "create" and draft.details["lines"][0]["requested_quantity"] == 1
    assert draft.lines[0].quantity is None and draft.lines[0].issues
    assert check_sources(request, "Can you send foil?").items[0].quantity is None
