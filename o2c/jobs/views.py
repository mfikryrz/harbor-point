import json
from secrets import compare_digest
import os
import uuid

from django.conf import settings
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from qstash import Receiver
from qstash.errors import SignatureError

from .models import Job
from .services import run_job, publish_due


@require_GET
def health(request):
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"service": "harbor-point", "database": "ready"})


def verified(request):
    current = os.getenv("QSTASH_CURRENT_SIGNING_KEY")
    upcoming = os.getenv("QSTASH_NEXT_SIGNING_KEY")
    signature = request.headers.get("Upstash-Signature")
    if not (signature and current and upcoming and settings.PUBLIC_ORIGIN):
        return False
    try:
        Receiver(current_signing_key=current, next_signing_key=upcoming).verify(
            signature=signature, body=request.body.decode(), url=settings.PUBLIC_ORIGIN + request.path)
        return True
    except (SignatureError, ValueError, UnicodeDecodeError):
        return False


@csrf_exempt
@require_POST
def reconcile(request):
    if not verified(request):
        return JsonResponse({"error": "invalid scheduler signature"}, status=403)
    return JsonResponse({"published": publish_due()})


@csrf_exempt
@require_POST
def dispatch(request):
    if not verified(request):
        return JsonResponse({"error": "invalid scheduler signature"}, status=403)
    try:
        job_id = int(json.loads(request.body)["job_id"])
        outcome = run_job(job_id)
    except (ValueError, KeyError, TypeError, Job.DoesNotExist):
        return JsonResponse({"error": "unknown job"}, status=400)
    if not Job.objects.filter(pk=job_id, kind="probe").exists():
        publish_due()
    return JsonResponse({"outcome": outcome})


@require_GET
def tick(request):
    secret = os.getenv("CRON_SECRET", "")
    if not secret or not compare_digest(request.headers.get("Authorization",""), "Bearer " + secret):
        return JsonResponse({"error":"scheduler authentication required"}, status=403)
    if request.GET.get("probe") == "new":
        from .transport import publish
        probe = Job.objects.create(kind="probe", source=uuid.uuid4().hex, sequence=timezone.now())
        publish(probe, 0)
        return JsonResponse({"probe":probe.source, "state":"submitted"}, status=202)
    if "probe" in request.GET:
        state = Job.objects.filter(kind="probe",source=request.GET["probe"]).values_list("state",flat=True).first()
        return JsonResponse({"state":state}, status=200 if state else 404)
    return JsonResponse({"published": publish_due()})
