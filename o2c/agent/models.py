from django.db import models

from o2c.workflow.models import Email


class InferenceCheckpoint(models.Model):
    """Confirmed provider stages, scoped to the same message, source, and run database."""

    email = models.ForeignKey(Email, on_delete=models.CASCADE, related_name="inference_checkpoints")
    model = models.CharField(max_length=160)
    prompt_version = models.CharField(max_length=40)
    source_digest = models.CharField(max_length=64)
    lookup = models.JSONField(null=True)
    extraction = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["email", "model", "prompt_version", "source_digest"],
                name="intake_checkpoint_identity",
            )
        ]
