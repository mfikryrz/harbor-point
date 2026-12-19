import gzip
import json
from datetime import datetime
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from o2c.erp.models import Contact, SalesOrder
from o2c.workflow.models import AuditEvent, Email, Notification


ARCHIVE = Path(__file__).resolve().parents[1] / "docs" / "results" / "reviewer-demo.json.gz"


@pytest.mark.django_db
def test_install_seed_then_refuse_to_overwrite_operator_history():
    with connection.cursor() as cursor:
        cursor.execute("SELECT nextval(pg_get_serial_sequence('erp_contact', 'id'))")
    call_command("import_pack")
    contact = Contact.objects.order_by("pk").first()
    call_command("install_demo", ARCHIVE)
    assert Contact.objects.get(customer_id=contact.customer_id, email=contact.email).pk == contact.pk
    assert Email.objects.filter(status="processed", case__isnull=False).count() == 40
    assert AuditEvent.objects.filter(kind="agent_interpretation").count() == 40
    assert SalesOrder.objects.count() == 21
    with gzip.open(ARCHIVE, "rt") as fixture:
        event = next(row for row in json.load(fixture) if row["model"] == "workflow.auditevent")
    assert AuditEvent.objects.get(pk=event["pk"]).created_at == datetime.fromisoformat(event["fields"]["created_at"])
    assert list(Notification.objects.values_list("status", flat=True)) == ["pending", "pending"]
    with pytest.raises(CommandError, match="case history"):
        call_command("install_demo", ARCHIVE)
    assert SalesOrder.objects.count() == 21


@pytest.mark.django_db
def test_reviewer_archive_cannot_load_accounts(tmp_path):
    path = tmp_path / "wrong-archive.json.gz"
    with gzip.open(path, "wt") as stream:
        json.dump([{"model": "auth.user", "pk": 30, "fields": {"username": "unexpected"}}], stream)
    with pytest.raises(CommandError, match="outside the reviewer demo"):
        call_command("install_demo", path)
    assert not Email.objects.exists()
