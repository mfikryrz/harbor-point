import gzip
import json
from pathlib import Path
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from o2c.erp.models import Customer
from o2c.workflow.models import Case, Email, Notification, PackImport


class Command(BaseCommand):
    help = "Load a measured archive only into an empty or untouched freshly seeded demo."

    def add_arguments(self, parser):
        parser.add_argument("path",type=Path)

    @transaction.atomic
    def handle(self,*args,**opts):
        path = opts["path"].resolve()
        with (gzip.open if path.suffix == ".gz" else open)(path, "rt", encoding="utf8") as source:
            rows = json.load(source)
        labels = {"workflow.packimport", "erp.customer", "erp.contact", "erp.address", "erp.product",
                  "erp.contractprice", "erp.inventory", "erp.incomingsupply", "erp.salesorder",
                  "erp.salesorderline", "workflow.case", "workflow.email", "workflow.proposal",
                  "workflow.proposalline", "workflow.auditevent", "workflow.notification"}
        if not isinstance(rows, list) or any(row.get("model") not in labels for row in rows):
            raise CommandError("The archive contains records outside the reviewer demo.")
        seeds = [row["fields"]["digest"] for row in rows if row["model"] == "workflow.packimport"]
        if len(seeds) != 1:
            raise CommandError("The demo must identify one opening snapshot.")
        with connection.cursor() as cur:
            cur.execute("LOCK TABLE workflow_email, workflow_case IN SHARE ROW EXCLUSIVE MODE")
        if Case.objects.exists() or Email.objects.exclude(status="pending").exists():
            raise CommandError("This database already has case history. Refusing to overwrite it.")
        marker = PackImport.objects.first()
        if (marker and marker.digest != seeds[0]) or (not marker and (Email.objects.exists() or Customer.objects.exists())):
            raise CommandError("This database contains data from a different or untracked source.")
        call_command("loaddata", str(path), verbosity=0)
        if Email.objects.filter(status="processed").count()!=40:
            raise CommandError("Incomplete archive; rolling back.")
        Notification.objects.filter(status="delivered_simulated").update(status="pending", delivered_at=None)
        self.stdout.write("Published 40 measured dispositions and their original audit history.")
