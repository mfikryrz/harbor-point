import os
from asgiref.sync import async_to_sync
from django.conf import settings
from pydantic import BaseModel
from vercel.queue import Topic, send


class WakeJob(BaseModel):
    job_id: int


TOPIC = Topic[WakeJob]("harbor-order-jobs")


def publish(job, delay):
    mode = os.getenv("O2C_QUEUE_TRANSPORT") or ("qstash" if os.getenv("QSTASH_TOKEN") else "vercel")
    if mode == "vercel":
        async_to_sync(send)(TOPIC, WakeJob(job_id=job.pk), delay=delay or None)
    elif mode == "qstash":
        from qstash import QStash
        if not settings.PUBLIC_ORIGIN.startswith("https://"):
            raise ValueError("Set the canonical HTTPS origin for QStash callbacks.")
        QStash(token=os.environ["QSTASH_TOKEN"]).message.publish_json(
            url=settings.PUBLIC_ORIGIN + "/internal/jobs/dispatch", body={"job_id":job.pk}, delay=delay or None, retries=3)
    else:
        raise ValueError("Unsupported O2C_QUEUE_TRANSPORT")
