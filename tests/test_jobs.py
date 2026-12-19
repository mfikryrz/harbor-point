from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from o2c.jobs.models import Job
from o2c.jobs.services import candidates, claim, discover_jobs, publish_due, run_job
from o2c.workflow.models import Case, Notification


@pytest.mark.django_db
def test_chronology_lease_and_recovery():
    now = timezone.now()
    later = Job.objects.create(kind="email", source="E017", sequence=now)
    first = Job.objects.create(kind="email", source="E033", sequence=now - timedelta(minutes=1))
    assert claim(later.pk) is None
    assert claim(first.pk)
    assert claim(first.pk) is None
    Job.objects.filter(pk=first.pk).update(lease_until=now-timedelta(seconds=1))
    calls = []
    assert run_job(first.pk, email_processor=calls.append) == "done"
    assert run_job(first.pk, email_processor=calls.append) == "unchanged"
    assert calls == ["E033"]
    assert [j.pk for j in candidates()] == [later.pk]


@pytest.mark.django_db
def test_simulated_mail_survives_worker_restart_without_duplicate():
    case = Case.objects.create(title="Late inbound supply")
    n = Notification.objects.create(case=case, dedupe_key="shortage:1", subject="Stock update", body="Out of stock",
                                    recipient="buyer@harbor.example")
    discover_jobs()
    j = Job.objects.get(kind="notice")
    assert run_job(j.pk) == "done"
    Job.objects.filter(pk=j.pk).update(state="pending")
    assert run_job(j.pk) == "done"
    n.refresh_from_db()
    assert n.status == "delivered_simulated"
    assert n.delivered_at and Notification.objects.count() == 1


@pytest.mark.django_db
def test_retryable_failure_never_becomes_inventory_or_order_result():
    j = Job.objects.create(kind="email", source="failure", sequence=timezone.now(), attempts=3)
    def outage(_):
        raise TimeoutError("do not persist sensitive raw input")
    assert run_job(j.pk,email_processor=outage) == "parked"
    j.refresh_from_db()
    assert j.error == "TimeoutError"
    assert not Notification.objects.exists()


@pytest.mark.django_db
def test_public_callback_needs_valid_provider_signature(client):
    assert client.post("/internal/jobs/reconcile",data={},content_type="application/json").status_code == 403
    assert client.post("/internal/jobs/dispatch",data={"job_id":1},content_type="application/json").status_code == 403


@pytest.mark.django_db
def test_queue_payload_is_only_job_id(settings,monkeypatch):
    settings.PUBLIC_ORIGIN = "https://harbor.example"
    monkeypatch.setenv("QSTASH_TOKEN","test-only")
    j = Job.objects.create(kind="email", source="E000", sequence=timezone.now())
    with patch("qstash.QStash") as q:
        assert publish_due() == 1
        assert publish_due() == 0
        assert q.return_value.message.publish_json.call_args.kwargs["body"] == {"job_id":j.pk}


@pytest.mark.django_db
def test_managed_probe_tracks_real_handler_completion(client, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "test-probe-only")
    path = "/internal/jobs/tick"
    assert client.get(path, {"probe": "new"}).status_code == 403
    headers = {"HTTP_AUTHORIZATION": "Bearer test-probe-only"}
    with patch("o2c.jobs.transport.publish") as publish:
        response = client.get(path, {"probe": "new"}, **headers)
        assert response.status_code == 202
        probe = Job.objects.get(source=response.json()["probe"], kind="probe")
        publish.assert_called_once_with(probe, 0)
    assert run_job(probe.pk) == "done"
    assert run_job(probe.pk) == "unchanged"
    assert client.get(path, {"probe": probe.source}, **headers).json() == {"state": "done"}
    assert not Case.objects.exists()


@pytest.mark.django_db
def test_hosted_wakeup_waits_for_the_business_commit(settings, django_capture_on_commit_callbacks):
    from o2c.jobs.services import wake_after_commit
    settings.HOSTED = True
    with patch("o2c.jobs.services.publish_due") as publish:
        with django_capture_on_commit_callbacks(execute=True):
            wake_after_commit()
            publish.assert_not_called()
        publish.assert_called_once_with()
