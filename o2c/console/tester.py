"""Customer-side simulation. All business decisions stay in the operator console."""

from functools import wraps
from uuid import uuid4

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from o2c.jobs.models import Job
from o2c.workflow import clarifications, simulation
from o2c.workflow.commands import LedgerError, can_simulate
from o2c.workflow.models import Email, Notification

from .views import page, render_page


def tester_page(view):
    @wraps(view)
    def protected(request, *args, **kwargs):
        if not can_simulate(request.user):
            return render_page(request, "tester_access", {}, status=403)
        return view(request, *args, **kwargs)

    return never_cache(login_required(protected, login_url="/login/"))


def deliveries():
    return Notification.objects.filter(
        status="delivered_simulated",
        recipient__iendswith=".example",
    ).select_related("question", "proposal__source_email")


WAITING = Q(question__isnull=False, question__closed_at=None, question__received_at=None)


@tester_page
@require_GET
def home(request):
    query = request.GET.get("q", "").strip()[:160]
    state = request.GET.get("state", "")
    rows = deliveries()
    waiting = rows.filter(WAITING).count()
    focus = request.GET.get("message", "")
    if focus.isascii() and focus.isdigit() and len(focus) <= 18:
        rows = rows.filter(pk=int(focus))
    if state == "waiting":
        rows = rows.filter(WAITING)
    elif state == "answered":
        rows = rows.filter(question__received_at__isnull=False)
    elif state == "notices":
        rows = rows.filter(question__isnull=True)
    if query:
        rows = rows.filter(
            Q(recipient__icontains=query)
            | Q(subject__icontains=query)
            | Q(body__icontains=query)
            | Q(question__reply__icontains=query)
            | Q(proposal__source_email_id__icontains=query)
        )
    rows = rows.order_by("-delivered_at", "-pk")
    return render_page(
        request,
        "tester",
        {
            "tester": True,
            "entries": page(request, rows),
            "focus": focus,
            "waiting": waiting,
            "selected": state,
            "q": query,
        },
    )


@tester_page
@require_POST
def reply(request, pk):
    notice = get_object_or_404(deliveries(), pk=pk, question__isnull=False)
    try:
        clarifications.receive(notice.question.pk, request.user, request.POST.get("body"))
    except LedgerError as exc:
        return render(request, "console/tester_error.html", {"tester": True, "error": str(exc)}, status=409)
    messages.success(request, "Reply saved. The operator can now review it in the original case.")
    return redirect(reverse("console:tester") + f"?message={pk}")


def sources():
    return Email.objects.filter(sender__iendswith=".example")


@tester_page
@require_GET
def library(request):
    rows = sources()
    state = request.GET.get("state", "")
    query = request.GET.get("q", "").strip()[:160]
    focus = request.GET.get("message", "")
    if focus:
        rows = rows.filter(pk=focus)
    elif state == "tests":
        rows = rows.exclude(simulated_by="")
    elif state == "pack":
        rows = rows.filter(simulated_by="")
    if query:
        rows = rows.filter(
            Q(sender__icontains=query)
            | Q(sender_name__icontains=query)
            | Q(subject__icontains=query)
            | Q(body__icontains=query)
            | Q(pk__icontains=query)
        )
    entries = page(request, rows.order_by("-received_at", "email_id"))
    waiting = [row.pk for row in entries if row.status == "pending"]
    states = dict(Job.objects.filter(kind="email", source__in=waiting).values_list("source", "state"))
    for row in entries:
        row.intake = states.get(row.pk, row.status)
    return render_page(
        request,
        "tester_library",
        {
            "tester": True,
            "entries": entries,
            "selected": state,
            "q": query,
            "focus": focus,
        },
    )


class NewEmail(forms.Form):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid4)
    sender = forms.ChoiceField(label="From")
    subject = forms.CharField(max_length=700)
    body = forms.CharField(label="Message", max_length=6000, widget=forms.Textarea(attrs={"rows": 9}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        options = [
            (email, f"{name} · {email}" if name else email) for email, name in simulation.senders().items()
        ]
        self.fields["sender"].choices = [("", "Choose a customer")] + sorted(
            options, key=lambda item: item[1]
        )


@tester_page
@require_http_methods(["GET", "POST"])
def compose(request):
    original = None
    initial = {}
    if request.GET.get("copy"):
        original = get_object_or_404(sources(), pk=request.GET["copy"])
        initial = dict(sender=original.sender, subject=original.subject, body=original.body)
    form = NewEmail(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            email, created = simulation.submit(request.user, **form.cleaned_data)
        except LedgerError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(
                request, "Email sent to the order inbox." if created else "This email was already sent."
            )
            return redirect(reverse("console:tester_library") + f"?message={email.pk}")
    return render_page(
        request,
        "tester_compose",
        {
            "tester": True,
            "form": form,
            "original": original,
            "recipient": simulation.INBOX,
            "business_date": simulation.business_date(),
        },
    )
