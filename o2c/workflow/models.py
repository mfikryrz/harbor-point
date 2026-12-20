from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone

from o2c.erp.models import Address, Customer, Product, SalesOrder


class PackImport(models.Model):
    """One immutable seed per database. Replays use independently seeded databases."""
    slot = models.CharField(primary_key=True, max_length=40, default="erp-inbox")
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    counts = models.JSONField(default=dict)


class Case(models.Model):
    title = models.CharField(max_length=300)
    intent = models.CharField(max_length=64, default="unknown")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class Email(models.Model):
    email_id = models.CharField(primary_key=True, max_length=64)
    received_at = models.DateTimeField(db_index=True)
    # Source timezone date. UTC storage may otherwise silently shift a late order to tomorrow.
    business_date = models.DateField(default=timezone.localdate)
    sender = models.EmailField(db_index=True)
    sender_name = models.CharField(max_length=200, blank=True)
    simulated_by = models.CharField(max_length=150, blank=True, default="")
    recipient = models.EmailField(blank=True)
    subject = models.CharField(max_length=700)
    body = models.TextField()
    attachments = models.JSONField(default=list)
    status = models.CharField(max_length=32, default="pending", db_index=True)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, null=True, blank=True, related_name="emails")

    class Meta:
        ordering = ["received_at", "email_id"]
        permissions = [("simulate_email", "Send fictional customer emails and replies")]


class Proposal(models.Model):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="proposals")
    source_email = models.ForeignKey(Email, on_delete=models.PROTECT, null=True, blank=True, related_name="proposals")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, null=True, blank=True)
    ship_to = models.ForeignKey(Address, on_delete=models.PROTECT, null=True, blank=True)
    action = models.CharField(max_length=32, default="create")
    status = models.CharField(max_length=32, default="draft", db_index=True)
    version = models.PositiveIntegerField(default=1)
    reasons = models.JSONField(default=list, encoder=DjangoJSONEncoder)
    evidence = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    customer_po = models.CharField(max_length=128, blank=True, default="")
    requested_date = models.DateField(null=True, blank=True)
    business_date = models.DateField()
    target_order = models.ForeignKey(
        SalesOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="amendment_proposals"
    )
    target_version = models.PositiveIntegerField(null=True, blank=True)
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="result_proposals")
    price_approved_version = models.PositiveIntegerField(null=True, blank=True)
    price_approved_by = models.CharField(max_length=180, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        permissions = [
            ("operate", "Review and act on operational proposals"),
            ("approve_price", "Approve special customer pricing"),
        ]

    def save(self, *args, **kwargs):
        if self.business_date is None:
            self.business_date = self.source_email.business_date if self.source_email_id else timezone.localdate()
        super().save(*args, **kwargs)


class ProposalLine(models.Model):
    proposal = models.ForeignKey(Proposal, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=500, blank=True)
    quantity = models.PositiveIntegerField(null=True, blank=True)
    unit_price = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    requested_price = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    issues = models.JSONField(default=list, encoder=DjangoJSONEncoder)

    class Meta:
        ordering = ["pk"]


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValueError("Audit events are append-only")

    def delete(self):
        raise ValueError("Audit events are append-only")


class AuditEvent(models.Model):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="events")
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, null=True, blank=True, related_name="events")
    actor = models.CharField(max_length=180)
    kind = models.CharField(max_length=80)
    detail = models.JSONField(default=dict, encoder=DjangoJSONEncoder)
    created_at = models.DateTimeField(auto_now_add=True)
    command_key = models.CharField(max_length=160, null=True, blank=True, unique=True)
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Audit events are append-only")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit events are append-only")


class Notification(models.Model):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="notifications")
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, null=True, blank=True, related_name="notifications")
    recipient = models.EmailField()
    subject = models.CharField(max_length=300)
    body = models.TextField()
    status = models.CharField(max_length=48, default="pending", db_index=True)
    dedupe_key = models.CharField(max_length=160, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)


class VerifiedReceipt(models.Model):
    """A verified external receipt line, scoped to one operator's case."""
    reference = models.CharField(primary_key=True, max_length=128)
    proposal = models.ForeignKey(Proposal, on_delete=models.PROTECT, related_name="stock_receipts")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    actor = models.CharField(max_length=180)
    note = models.TextField()
    on_hand_before = models.PositiveIntegerField()
    on_hand_after = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="receipt_quantity_positive"),
        ]


class Clarification(models.Model):
    """One question and at most one simulated reply. Follow-ups get a new thread key."""
    proposal = models.ForeignKey(Proposal, related_name="questions", on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    notice = models.OneToOneField(Notification, related_name="question", on_delete=models.PROTECT)
    reply = models.TextField(blank=True)
    received_at = models.DateTimeField(null=True)
    analyzed_at = models.DateTimeField(null=True)
    suggestion = models.JSONField(default=dict)
    closed_at = models.DateTimeField(null=True)
    outcome = models.CharField(max_length=48, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["proposal"], condition=models.Q(closed_at__isnull=True),
                                    name="one_open_clarification_per_proposal")
        ]
