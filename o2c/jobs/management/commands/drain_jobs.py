import time
from django.core.management.base import BaseCommand
from o2c.jobs.services import candidates, discover_jobs, run_job

class Command(BaseCommand):
    help = "Drive the durable queue locally. --watch also waits for scheduled retries."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        while True:
            discover_jobs()
            jobs = candidates()
            for job in jobs:
                self.stdout.write(f"{job.kind} {job.source}: {run_job(job.pk)}")
            if not jobs:
                if not options["watch"]:
                    break
                time.sleep(2)
