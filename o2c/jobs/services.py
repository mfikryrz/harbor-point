"""Durable tasks for bounded web invocations and the local worker."""
import math
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import ControlEvent, FlowControl, Job

FLOWS = ("create", "revise", "cancel", "price")
RETRY_LIMIT = 4
LEASE_SECONDS = 240


def automation_enabled(action):
    return not FlowControl.objects.filter(action=action, enabled=False).exists()


def wake_after_commit():
    """Notify the hosted worker only after the durable change becomes visible."""
    if settings.HOSTED:
        transaction.on_commit(publish_due, robust=True)


@transaction.atomic
def set_flow(action, enabled, reason, actor):
    if not actor.is_active or not (actor.is_staff or actor.has_perm("workflow.approve_price")):
        raise PermissionDenied
    if action not in FLOWS or not reason.strip():
        raise ValidationError("Choose a recognized flow and explain the change.")
    FlowControl.objects.update_or_create(action=action, defaults={"enabled": enabled, "reason": reason, "updated_by": actor})
    ControlEvent.objects.create(actor=actor.get_username(), action=action, reason=f"enabled={enabled}. {reason}")


@transaction.atomic
def retry_parked(job_id, actor):
    if not actor.is_active or not (actor.is_staff or actor.has_perm("workflow.operate") or actor.has_perm("workflow.approve_price")):
        raise PermissionDenied
    job = Job.objects.select_for_update().get(pk=job_id)
    if job.state != "parked":
        raise ValidationError("Only a parked job can be retried.")
    job.state, job.attempts, job.published_at, job.run_after = "pending", 0, None, timezone.now()
    job.save()
    ControlEvent.objects.create(actor=actor.get_username(), action="retry_job", reason=f"{job.kind} {job.source}")
    wake_after_commit()


def discover_jobs():
    from o2c.workflow.models import Clarification, Email, Notification
    for kind, rows in (
        ("email", Email.objects.filter(status="pending").values_list("email_id", "received_at")),
        ("notice", Notification.objects.filter(status="pending").values_list("pk", "created_at")),
        ("reply", Clarification.objects.filter(received_at__isnull=False, analyzed_at=None, closed_at=None).values_list("pk", "received_at")),
    ):
        Job.objects.bulk_create([Job(kind=kind, source=str(key), sequence=timestamp) for key, timestamp in rows],
                                ignore_conflicts=True)


def candidates():
    now = timezone.now()
    active = Job.objects.filter(state__in=["pending", "running"])
    first = active.filter(kind="email").order_by("sequence", "source").first()
    notices = list(active.filter(kind__in=("notice", "reply"), run_after__lte=now).order_by("sequence")[:8])
    return [j for j in [*notices, first] if j and j.run_after <= now and (not j.lease_until or j.lease_until <= now)]


@transaction.atomic
def claim(job_id):
    job = Job.objects.select_for_update().get(pk=job_id)
    now = timezone.now()
    if job.state in ("done", "parked") or job.run_after > now or (job.lease_until and job.lease_until > now):
        return None
    if job.kind == "email":
        oldest = Job.objects.filter(kind="email", state__in=["pending", "running"]).order_by("sequence","source").first()
        if oldest.pk != job.pk:
            return None
    job.state = "running"
    job.attempts += 1
    job.lease = uuid.uuid4()
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    job.save()
    return job


@transaction.atomic
def deliver_simulated(notification_id):
    from o2c.workflow.models import Notification
    n = Notification.objects.select_for_update().get(pk=notification_id)
    if n.status == "pending":
        n.status = "delivered_simulated"
        n.delivered_at = timezone.now()
        n.save(update_fields=["status", "delivered_at"])
        if n.dedupe_key.startswith("clarify:"):
            from o2c.workflow.commands import log_event
            log_event(n.case, "question_delivered_in_simulation", "mailbox", {
                "recipient": n.recipient, "question": n.question.pk,
            }, n.proposal, f"notice-delivered:{n.pk}")


def run_job(job_id, *, email_processor=None):
    job = claim(job_id)
    if not job:
        return "unchanged"
    try:
        if job.kind == "email":
            from o2c.agent.pipeline import process_email
            (email_processor or process_email)(job.source)
        elif job.kind == "notice":
            deliver_simulated(job.source)
        elif job.kind == "reply":
            from o2c.workflow.clarifications import analyze_reply
            analyze_reply(job.source)
        elif job.kind != "probe":
            raise ValueError("Unknown job kind")
    except Exception as exc:
        # Provider bodies can contain message data. Persist only the class and HTTP status.
        status = getattr(exc, "status_code", None)
        error = f"{type(exc).__name__}" + (f" (HTTP {status})" if status else "")
        delay = min(300, 5 * 2 ** job.attempts)
        headers = getattr(getattr(exc, "response", None), "headers", {}) or {}
        try:
            delay = max(delay, float(headers.get("retry-after", 0)))
        except (TypeError, ValueError):
            pass
        state = "parked" if job.attempts >= RETRY_LIMIT else "pending"
        Job.objects.filter(pk=job.pk, lease=job.lease).update(state=state, lease=None, lease_until=None,
            run_after=timezone.now()+timedelta(seconds=delay), error=error, published_at=None)
        return state
    Job.objects.filter(pk=job.pk, lease=job.lease).update(state="done", lease=None, lease_until=None, error="")
    return "done"


def publish_due():
    from .transport import publish
    discover_jobs()
    active = Job.objects.filter(state__in=("pending", "running"))
    next_email = active.filter(kind="email").order_by("sequence", "source").first()
    scheduled = list(active.filter(kind__in=("notice", "reply")).order_by("sequence")[:8])
    if next_email:
        scheduled.append(next_email)
    count = 0
    for job in scheduled:
        now = timezone.now()
        if job.published_at and now - job.published_at < timedelta(seconds=120):
            continue
        ready_at = max(job.run_after, job.lease_until or job.run_after)
        delay = max(0, math.ceil((ready_at-now).total_seconds()))
        publish(job, delay)
        Job.objects.filter(pk=job.pk, state=job.state, attempts=job.attempts).update(published_at=now)
        count += 1
    return count
