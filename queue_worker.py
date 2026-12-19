"""Vercel's managed queue invokes the same idempotent handlers as QStash and local CI."""
import os
from asgiref.sync import sync_to_async
from vercel.queue import subscribe
from o2c.jobs.transport import TOPIC, WakeJob


@subscribe(topic=TOPIC, consumer_group="order-desk", max_concurrency=1, max_attempts=6, retry_after=30)
async def process_wake(message: WakeJob) -> None:
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from o2c.jobs.services import run_job, publish_due
    from o2c.jobs.models import Job
    await sync_to_async(run_job)(message.job_id)
    if not await Job.objects.filter(pk=message.job_id, kind="probe").aexists():
        await sync_to_async(publish_due)()
