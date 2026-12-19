import os
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from qstash import QStash

class Command(BaseCommand):
    help = "Create or update the production recovery schedule."

    def handle(self, *args, **kwargs):
        if not settings.PUBLIC_ORIGIN.startswith("https://"):
            raise CommandError("Set O2C_PUBLIC_ORIGIN to the stable demo origin.")
        QStash(token=os.environ["QSTASH_TOKEN"]).schedule.create(
            destination=settings.PUBLIC_ORIGIN + "/internal/jobs/reconcile",
            cron="*/5 * * * *", schedule_id="harbor-point-o2c-reconcile",
        )
        self.stdout.write("Scheduler configured.")
