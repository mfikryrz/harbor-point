from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from o2c.workflow.services import LedgerError, record_receipt


class Command(BaseCommand):
    help = "Post a physically verified warehouse receipt to a proposal. Replaying a receipt line is idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--proposal", required=True, type=int)
        parser.add_argument("--sku", required=True)
        parser.add_argument("--quantity", required=True, type=int)
        parser.add_argument("--reference", required=True)
        parser.add_argument("--operator", required=True)
        parser.add_argument("--note", required=True)

    def handle(self, *args, **options):
        user = get_user_model().objects.filter(username=options["operator"]).first()
        try:
            result = record_receipt(options["proposal"], user, sku=options["sku"], quantity=options["quantity"],
                                    reference=options["reference"], note=options["note"])
        except LedgerError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Receipt {result.pk}, {result.product_id}: {result.on_hand_before} → {result.on_hand_after} on hand.")
