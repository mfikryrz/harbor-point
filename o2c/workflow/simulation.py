"""Store a fictional inbound message once and use the ordinary intake worker."""

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from o2c.erp.models import Contact
from o2c.jobs.services import wake_after_commit
from .commands import LedgerError, can_simulate
from .models import Email

INBOX = "orders@harborpointsupply.example"


def senders():
    """Include unregistered senders from the pack for identity review scenarios."""
    examples = Email.objects.filter(simulated_by="", sender__iendswith=".example")
    choices = dict(examples.values_list("sender", "sender_name"))
    choices.update(
        Contact.objects.filter(email__iendswith=".example").order_by("pk").values_list("email", "name")
    )
    return choices


def business_date():
    # Use the pack's business day for relative dates, pricing and stock.
    return (
        Email.objects.filter(simulated_by="").aggregate(day=Max("business_date"))["day"]
        or timezone.localdate()
    )


@transaction.atomic
def submit(user, *, token, sender, subject, body):
    if not can_simulate(user):
        raise LedgerError("forbidden", "Sign in as a tester to send simulated email.")
    names = senders()
    if sender not in names:
        raise LedgerError("invalid", "Choose a fictional sender from the list.")
    subject, body = subject.strip(), body.strip()
    if not subject or len(subject) > 700 or any(c in subject for c in "\r\n\x00"):
        raise LedgerError("invalid", "Enter a single subject line of up to 700 characters.")
    if not body or len(body) > 6000 or "\x00" in body:
        raise LedgerError("invalid", "Enter a message of 1 to 6,000 characters.")
    values = dict(sender=sender, subject=subject, body=body, simulated_by=user.get_username())
    email, created = Email.objects.get_or_create(
        email_id=f"T-{token.hex}",
        defaults=dict(
            **values,
            sender_name=names[sender],
            recipient=INBOX,
            received_at=timezone.now(),
            business_date=business_date(),
        ),
    )
    if created:
        wake_after_commit()
    elif any(getattr(email, field) != value for field, value in values.items()):
        raise LedgerError("conflict", "This draft has already been sent. Start a new email to send changes.")
    return email, created
