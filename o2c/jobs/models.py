from django.conf import settings
from django.db import models
from django.utils import timezone


class Job(models.Model):
    kind = models.CharField(max_length=16)
    source = models.CharField(max_length=80)
    sequence = models.DateTimeField()
    state = models.CharField(max_length=12, default="pending", db_index=True)
    run_after = models.DateTimeField(default=timezone.now)
    published_at = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    lease = models.UUIDField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=240, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["kind", "source"], name="unique_job_source")]
        indexes = [models.Index(fields=["kind", "state", "sequence"], name="jobs_schedule_idx")]


class FlowControl(models.Model):
    action = models.CharField(max_length=24, primary_key=True)
    enabled = models.BooleanField(default=True)
    reason = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)


class ControlEvent(models.Model):
    actor = models.CharField(max_length=150)
    action = models.CharField(max_length=32)
    reason = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
