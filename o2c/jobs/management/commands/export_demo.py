import gzip
import json
from pathlib import Path
from django.core import serializers
from django.core.management.base import BaseCommand, CommandError
from o2c.workflow.models import AuditEvent, Email, Notification, Proposal, ProposalLine, Case, PackImport
from o2c.erp.models import Customer, Contact, Address, Product, ContractPrice, Inventory, IncomingSupply, SalesOrder, SalesOrderLine


class Command(BaseCommand):
    help = "Export a completed, measured synthetic-data run for a pristine reviewer environment."

    def add_arguments(self, parser):
        parser.add_argument("path",type=Path)

    def handle(self,*args,**opts):
        emails=Email.objects.all()
        events=AuditEvent.objects.filter(kind="agent_interpretation")
        valid = {e.detail.get("email_id") for e in events
                 if str(e.detail.get("model", "")).startswith("openai/gpt-oss-")
                 and any(call.get("prompt_tokens", 0) > 0 for call in e.detail.get("calls", []))}
        if emails.count()!=40 or emails.exclude(status="processed").exists() or valid!=set(emails.values_list("pk",flat=True)):
            raise CommandError("A complete 40-email live run is required for this export.")
        tables=(PackImport,Customer,Contact,Address,Product,ContractPrice,Inventory,IncomingSupply,SalesOrder,SalesOrderLine,
                Case,Email,Proposal,ProposalLine,AuditEvent,Notification)
        models=(row for cls in tables for row in cls.objects.order_by("pk"))
        records=json.loads(serializers.serialize("json",models))
        p=opts["path"]
        with gzip.open(p,"wt",encoding="utf8") as f:
            json.dump(records,f,separators=(",",":"))
        self.stdout.write(f"Exported measured reviewer run to {p} ({len(records)} records).")
