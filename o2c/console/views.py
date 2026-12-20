from collections import Counter
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from o2c.erp.models import Address, Customer, Product, SalesOrder
from o2c.jobs.models import ControlEvent, FlowControl, Job
from o2c.jobs.services import retry_parked, set_flow
from o2c.workflow import services, clarifications as chat
from .review import prefill, review_context
from o2c.workflow.commands import can_simulate, source_accounts
from o2c.workflow.models import AuditEvent, Case, Clarification, Email, Notification, Proposal, ProposalLine
from o2c.workflow.pricing import price_bounds, reference_price

from .forms import DraftForm, DraftLines
from .interpretations import attach_interpretations
from .presentation import attach_case_titles, describe_line

OPEN = ("draft", "review", "price_review", "blocked")
REVIEW = ("review", "draft", "price_review")
ORDER_ACTIONS = ("create", "revise", "cancel")
FILTERS = (
    ("", "All emails"),
    ("review", "Needs review"),
    ("waiting", "Awaiting reply"),
    ("answered", "Reply received"),
    ("price_review", "Price approval"),
    ("blocked", "Blocked"),
    ("released", "Released"),
    ("pending", "Awaiting intake"),
    ("tests", "Test emails"),
    ("parked", "Parked jobs"),
    ("routed", "Routed"),
    ("rejected", "Rejected"),
    ("reverted", "Reverted"),
)
FLOWS = {
    "create": "New order release",
    "revise": "Order revision",
    "cancel": "Order cancellation",
    "price": "Delegated price approval",
}


def operator_page(view):
    @wraps(view)
    def protected(request, *args, **kwargs):
        if request.path == reverse("console:inbox") and can_simulate(request.user):
            return redirect("console:tester")
        if not services.can_operate(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return login_required(protected, login_url="/login/")


class ConsoleLogin(LoginView):
    template_name = "console/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        target = self.get_redirect_url()
        if can_simulate(self.request.user):
            return target if target.startswith("/tester/") else reverse("console:tester")
        return self.get_default_redirect_url() if target.startswith("/tester/") else super().get_success_url()

    def get_default_redirect_url(self):
        return reverse("console:inbox")


@require_POST
def sign_out(request):
    logout(request)
    return redirect("console:login")


def page(request, objects, size=20):
    return Paginator(objects, size).get_page(request.GET.get("page", 1))


def render_page(request, name, ctx, *, status=200):
    ctx["can_price"] = request.user.has_perm("workflow.approve_price")
    ctx["can_manage_flow"] = request.user.is_staff or ctx["can_price"]
    ctx["active_nav"] = name if ctx.get("tester") or name in {"inbox", "pricing", "activity", "mailbox", "controls"} else "inbox"
    params = request.GET.copy()
    params.pop("page", None)
    ctx["page_query"] = params.urlencode()
    return render(request, f"console/{name}.html", ctx, status=status)


def case_summary(proposals):
    counts = Counter(item.status for item in proposals)
    if not counts:
        return {"state": "routed", "total": 0, "order_count": 0, "released": 0}
    priorities = ("blocked", "price_review", "review", "draft")
    state = next((value for value in priorities if counts[value]), None)
    if not state:
        state = next(iter(counts)) if len(counts) == 1 else "mixed"
    return {
        "state": state, "total": len(proposals),
        "order_count": sum(p.action in ORDER_ACTIONS for p in proposals),
        "released": counts["released"],
    }


@operator_page
def inbox(request):
    search = request.GET.get("q", "").strip()[:160]
    selected = request.GET.get("state", "")
    emails = Email.objects.select_related("case").prefetch_related("case__proposals__customer", "case__proposals__questions")
    if search:
        emails = emails.filter(
            Q(email_id__icontains=search) | Q(subject__icontains=search) | Q(sender__icontains=search)
            | Q(sender_name__icontains=search) | Q(case__proposals__customer__name__icontains=search)
            | Q(case__proposals__customer_po__icontains=search) | Q(case__proposals__order__so_number__icontains=search)
        ).distinct()
    if selected == "pending":
        emails = emails.filter(case__isnull=True)
    elif selected == "tests":
        emails = emails.exclude(simulated_by="")
    elif selected == "parked":
        emails = emails.filter(email_id__in=Job.objects.filter(kind="email", state="parked").values("source"))
    elif selected in ("waiting", "answered"):
        emails = emails.filter(case__proposals__questions__in=Clarification.objects.filter(
            closed_at=None, received_at__isnull=selected == "waiting")).distinct()
    elif selected == "review":
        emails = emails.filter(case__proposals__status__in=REVIEW).distinct()
    elif selected in dict(FILTERS) and selected:
        emails = emails.filter(case__proposals__status=selected).distinct()
    entries = page(request, emails.order_by("-received_at", "email_id"))
    pending_ids = [email.pk for email in entries.object_list if not email.case_id]
    pending_jobs = dict(Job.objects.filter(kind="email", source__in=pending_ids).values_list("source", "state"))
    for email in entries.object_list:
        proposals = list(email.case.proposals.all()) if email.case_id else []
        if email.case_id:
            attach_case_titles([email.case], proposals)
        email.summary = case_summary(proposals) if email.case_id else {"state": pending_jobs.get(email.pk, "pending"), "total": 0}
        questions = [q for p in proposals for q in p.questions.all() if not q.closed_at]
        email.reply_state = ("Reply received" if any(q.received_at for q in questions) else "Awaiting reply") if questions else ""
        email.account_name = next((p.customer.name for p in proposals if p.customer_id), email.sender_name or email.sender)
    replies = Clarification.objects.filter(closed_at=None).aggregate(
        waiting=Count("proposal__case_id", filter=Q(received_at=None), distinct=True),
        answered=Count("proposal__case_id", filter=Q(received_at__isnull=False), distinct=True),
    )
    stats = Proposal.objects.aggregate(
        needs_review=Count("pk", filter=Q(status__in=REVIEW)),
        blocked=Count("pk", filter=Q(status="blocked")),
        released=Count("pk", filter=Q(status="released")),
    )
    stats["emails"] = Email.objects.count()
    stats["pending"] = Email.objects.filter(case__isnull=True).count()
    return render_page(request, "inbox", {
        "entries": entries, "stats": stats, "replies": replies, "q": search, "selected": selected, "filters": FILTERS,
    })


@operator_page
def email_detail(request, email_id):
    email = get_object_or_404(Email, pk=email_id)
    if email.case_id:
        return redirect("console:case", pk=email.case_id)
    job = Job.objects.filter(kind="email", source=email.pk).first()
    return render_page(request, "email", {"email": email, "job": job})


def load_proposals():
    return Proposal.objects.select_related("case", "customer", "ship_to", "source_email", "order", "target_order").prefetch_related("lines__product")


def prepare_proposal(proposal):
    lines = list(proposal.lines.all())
    proposal.has_prices = any(
        line.requested_price is not None and line.requested_price != line.unit_price for line in lines
    )
    amounts = []
    discounts = []
    percentages = []
    # Intake stores source evidence in the same order as proposal lines.
    evidence = proposal.evidence.get("lines") or []
    for index, line in enumerate(lines):
        positions = proposal.evidence.get("source_positions")
        pos = positions.get(str(line.pk)) if positions is not None else index
        describe_line(line, evidence[pos] if pos is not None and pos < len(evidence) else {})
        price = line.requested_price if line.requested_price is not None else line.unit_price
        line.extended = line.quantity * price if line.quantity is not None and price is not None else None
        if line.extended is not None:
            amounts.append(line.extended)
        if line.requested_price is not None and line.unit_price is not None and line.quantity is not None:
            difference = max(Decimal("0"), line.unit_price - line.requested_price)
            discounts.append(difference * line.quantity)
            if line.unit_price:
                percentages.append(100 * difference / line.unit_price)
    proposal.display_lines = lines
    proposal.display_total = sum(amounts, Decimal("0")) if lines and len(amounts) == len(lines) else None
    proposal.discount = sum(discounts, Decimal("0")) if len(amounts) == len(lines) else None
    proposal.largest_discount = max(percentages, default=None)
    if proposal.customer_id and proposal.has_prices:
        try:
            limit_percent, limit_usd, policy_name = price_bounds(proposal)
            proposal.delegation = {"percent": limit_percent, "amount": limit_usd, "policy": policy_name}
        except services.LedgerError as exc:
            proposal.price_policy_issue = str(exc)
    proposal.editable = proposal.status in OPEN
    proposal.can_release = (
        proposal.editable and proposal.action in ORDER_ACTIONS and proposal.status != "price_review"
        and (lines or proposal.action == "cancel") and proposal.customer_id and proposal.ship_to_id
        and (proposal.action == "create" or proposal.target_order_id)
        and not proposal.reasons
        and not any(line.issues or not line.product_id or line.quantity is None for line in lines)
        and (not proposal.has_prices or proposal.price_approved_version == proposal.version)
    )
    proposal.can_reverse = proposal.status == "released" and proposal.action == "revise"
    return proposal


def case_context(case, *, error=""):
    proposals = [prepare_proposal(p) for p in load_proposals().filter(case=case).order_by("pk")]
    attach_case_titles([case], proposals)
    notices = list(case.notifications.filter(question__isnull=True).order_by("-created_at"))
    shortage_ids = {notice.proposal_id for notice in notices if notice.dedupe_key.startswith("shortage:")}
    for proposal in proposals:
        proposal.allow_receipt = proposal.editable and proposal.pk in shortage_ids
        review_context(proposal)
    events = list(case.events.order_by("-created_at", "-pk"))
    attach_interpretations(events, ((p.case_id, p.source_email_id, p.evidence) for p in proposals))
    return {
        "case": case,
        "source_emails": case.emails.order_by("received_at", "pk"),
        "proposals": proposals,
        "summary": case_summary(proposals),
        "events": events,
        "notices": notices,
        "error": error,
    }


@operator_page
def case_detail(request, pk):
    case = get_object_or_404(Case, pk=pk)
    return render_page(request, "case", case_context(case))


@operator_page
def order_detail(request, so_number):
    order = get_object_or_404(SalesOrder.objects.select_related("customer", "ship_to"), pk=so_number)
    lines = list(order.lines.select_related("product").order_by("line_no"))
    for line in lines:
        line.extended = line.qty_ordered * line.unit_price
    related = Proposal.objects.select_related("case").filter(Q(order=order) | Q(target_order=order)).order_by("-updated_at")
    attach_case_titles(p.case for p in related)
    return render_page(request, "order", {
        "order": order, "lines": lines, "related": related,
        "total": sum((line.extended for line in lines), Decimal("0")),
    })


def command_failure(request, proposal, exc):
    status = {"forbidden": 403, "conflict": 409}.get(exc.code, 422)
    return render_page(request, "case", case_context(proposal.case, error=str(exc)), status=status)


@operator_page
@require_POST
def receipt(request, pk):
    proposal = get_object_or_404(Proposal.objects.select_related("case"), pk=pk)
    if not proposal.case.notifications.filter(proposal=proposal, dedupe_key__startswith="shortage:").exists():
        raise Http404
    reference = request.POST.get("reference", "").strip()
    note = request.POST.get("note", "").strip()
    if len(reference) > 128 or len(note) > 2000:
        return HttpResponseBadRequest("The receipt reference or verification note is too long.")
    try:
        services.record_receipt(
            pk, request.user, reference=reference, sku=request.POST.get("sku", "").strip(),
            quantity=request.POST.get("quantity", "").strip(), note=note,
        )
    except services.LedgerError as exc:
        return command_failure(request, proposal, exc)
    messages.success(request, "Verified receipt recorded. The order still requires a release decision.")
    return redirect("console:case", pk=proposal.case_id)


@operator_page
@require_POST
def command(request, pk, command):
    proposal = get_object_or_404(Proposal.objects.select_related("case"), pk=pk)
    try:
        version = int(request.POST["version"])
        if version < 1:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return HttpResponseBadRequest("An order version is required. Reload the case.")
    note = request.POST.get("note", "").strip()
    if len(note) > 2000:
        return HttpResponseBadRequest("Verification notes must be at most 2,000 characters.")
    commands = {
        "release": (services.release, "Order transaction recorded."),
        "submit-price": (services.submit_price, "Price submitted. Review the updated order status."),
        "approve-price": (services.approve_price, "Special price approved for this proposal."),
        "reject": (services.reject, "Proposal rejected."),
        "undo": (services.undo_revision, "Revision reversed."),
    }
    if command not in commands:
        raise Http404
    if command == "approve-price" and not request.user.has_perm("workflow.approve_price"):
        raise PermissionDenied
    if command in ("approve-price", "submit-price", "reject", "undo") and not note:
        return render_page(request, "case", case_context(proposal.case, error="Record a verification note or reason for this decision."), status=422)
    handler, success = commands[command]
    try:
        if command == "release":
            handler(pk, version, request.user)
        else:
            handler(pk, version, request.user, note=note)
    except services.LedgerError as exc:
        return command_failure(request, proposal, exc)
    messages.success(request, success)
    return redirect("console:case", pk=proposal.case_id)


@operator_page
@require_GET
@never_cache
def draft_reference(request, pk):
    """Price an unsaved selection using the same business date and rules as a draft save."""
    proposal = get_object_or_404(Proposal, pk=pk, status__in=OPEN)
    customer_id = request.GET.get("customer")
    if not customer_id or not request.GET.get("sku"):
        return JsonResponse({"error": "Select a customer and a product."}, status=400)
    if customer_id != proposal.customer_id:
        accounts = source_accounts(proposal)
        if accounts and customer_id not in accounts:
            return JsonResponse({"error": "Select a customer registered to this sender."}, status=422)
        proposal.customer = get_object_or_404(Customer, pk=customer_id)
    if proposal.action == "revise":
        target = request.GET.get("target_order", proposal.target_order_id)
        proposal.target_order = None
        if target:
            proposal.target_order = get_object_or_404(SalesOrder, pk=target, customer_id=customer_id)
    product = get_object_or_404(Product, pk=request.GET.get("sku"))
    try:
        price = reference_price(proposal, ProposalLine(product=product))
    except services.LedgerError as exc:
        return JsonResponse({"error": str(exc)}, status=422)
    return JsonResponse({"price": price, "unit": product.sell_uom, "pack": product.pack})


@operator_page
@require_http_methods(["GET", "POST"])
def edit(request, pk):
    proposal = prepare_proposal(get_object_or_404(load_proposals(), pk=pk))
    if not proposal.editable:
        return render_page(request, "case", case_context(proposal.case, error="This proposal is closed."), status=409)
    current = proposal.display_lines
    initial = {
        "version": proposal.version, "customer": proposal.customer_id, "ship_to": proposal.ship_to_id,
        "customer_po": proposal.customer_po, "requested_date": proposal.requested_date,
        "target_order": proposal.target_order_id,
    }
    initial_lines = [{
        "line_id": line.pk, "product": line.product_id, "quantity": line.quantity,
        "requested_price": line.requested_price,
    } for line in current]
    data = request.POST if request.method == "POST" else None
    try:
        preview = prefill(proposal, request.GET, initial_lines)
    except services.LedgerError as exc:
        return command_failure(request, proposal, exc)
    form = DraftForm(data, initial=initial, action=proposal.action)
    formset = DraftLines(data, initial=initial_lines, prefix="lines", form_kwargs={"allow_zero": proposal.action == "revise"})
    status = 200
    if request.method == "POST":
        status = 422
        header_valid = form.is_valid()
        lines_valid = formset.is_valid()
        if header_valid and lines_valid:
            # The form corresponds to exactly one snapshot of the proposal.
            # A deliberately altered management form must not drop or swap ledger lines.
            ids = [row.cleaned_data.get("line_id") for row in formset]
            if (ids[:len(current)] != [line.pk for line in current] or any(ids[len(current):])
                    or (len(ids) > len(current) and proposal.action not in ("create", "revise"))):
                form.add_error(None, "Order lines have changed. Reload the case before editing.")
                status = 409
            else:
                values = form.cleaned_data
                changes = [{
                    "id": row.cleaned_data["line_id"],
                    "remove": row.cleaned_data["remove"],
                    "product_id": row.cleaned_data["product"].pk if row.cleaned_data["product"] else None,
                    "quantity": row.cleaned_data["quantity"],
                    "requested_price": row.cleaned_data["requested_price"],
                    "resolve_issues": row.cleaned_data["resolve_issues"],
                } for row in formset if row.cleaned_data and (row.cleaned_data["line_id"] or not row.cleaned_data["remove"])]
                header = {
                    "customer_id": values["customer"].pk if values["customer"] else None,
                    "ship_to_id": values["ship_to"].pk if values["ship_to"] else None,
                    "customer_po": values["customer_po"],
                    "requested_date": values["requested_date"],
                    "resolve_reasons": values["resolve_reasons"],
                }
                if values["customer_confirmed"]:
                    header["customer_confirmed"] = True
                if "target_order" in values:
                    target = values["target_order"]
                    header["target_order_id"] = target.pk if target else None
                if (any(row["resolve_issues"] for row in changes) or header["customer_id"] != proposal.customer_id) and not values["note"]:
                    form.add_error("note", "Record what you verified before changing identity or clearing issues.")
                else:
                    try:
                        services.edit_draft(pk, values["version"], request.user, header=header, lines=changes,
                                            note=values["note"], reply_id=getattr(preview["reply"], "pk", None),
                                            from_order=getattr(preview["prior"], "pk", ""))
                    except services.LedgerError as exc:
                        if exc.code in ("conflict", "forbidden"):
                            return command_failure(request, proposal, exc)
                        form.add_error(None, str(exc))
                    else:
                        messages.success(request, "Draft saved. Review the updated proposal before release.")
                        return redirect("console:case", pk=proposal.case_id)
    attach_case_titles([proposal.case])
    return render_page(request, "edit", {
        "proposal": proposal, "form": form, "formset": formset, **preview,
        "line_rows": [(current[i] if i < len(current) else None, row) for i, row in enumerate(formset)],
        "address_customers": dict(Address.objects.values_list("pk", "customer_id")),
    }, status=status)


@operator_page
@require_POST
def report(request, pk):
    case = get_object_or_404(Case, pk=pk)
    note = request.POST.get("note", "").strip()
    if not 1 <= len(note) <= 2000:
        return render_page(request, "case", case_context(case, error="Describe the decision to investigate in 1–2,000 characters."), status=422)
    proposal = None
    if request.POST.get("proposal"):
        try:
            proposal_id = int(request.POST["proposal"])
        except ValueError:
            return HttpResponseBadRequest("A valid proposal ID is required.")
        proposal = get_object_or_404(Proposal, case=case, pk=proposal_id)
    services.log_event(case, "decision_reported", actor=request.user.get_username(), detail={"note": note}, proposal=proposal)
    messages.success(request, "Decision reported for investigation.")
    return redirect("console:case", pk=pk)


@operator_page
def pricing(request):
    active = load_proposals().filter(
        Q(status="price_review") | Q(status__in=("draft", "review"), lines__requested_price__isnull=False)
    ).distinct().order_by("-updated_at", "-pk")
    prices = [p for p in (prepare_proposal(item) for item in active) if p.has_prices or p.status == "price_review"]
    entries = page(request, prices)
    attach_case_titles(p.case for p in entries.object_list)
    return render_page(request, "pricing", {"entries": entries})


@operator_page
def mailbox(request):
    selected = request.GET.get("state", "delivered")
    notices = Notification.objects.select_related("case", "proposal", "question").order_by("-created_at", "-pk")
    focus = request.GET.get("message", "")
    if focus.isdecimal() and len(focus) < 18:
        notices = notices.filter(pk=focus)
        selected = "all"
    if selected == "outbox":
        notices = notices.exclude(status="delivered_simulated")
    elif selected != "all":
        selected = "delivered"
        notices = notices.filter(status="delivered_simulated")
    q = request.GET.get("q", "").strip()[:160]
    if q:
        notices = notices.filter(Q(recipient__icontains=q) | Q(subject__icontains=q) | Q(case__title__icontains=q))
    return render_page(request, "mailbox", {"entries": page(request, notices), "selected": selected, "q": q, "focus": focus})


@operator_page
def activity(request):
    events = AuditEvent.objects.select_related("case", "proposal").order_by("-created_at", "-pk")
    q = request.GET.get("q", "").strip()[:160]
    if q:
        event_key = "_".join(q.split())
        events = events.filter(
            Q(kind__icontains=event_key) | Q(kind__icontains=q)
            | Q(actor__icontains=q) | Q(case__title__icontains=q)
        )
    if request.GET.get("reported") == "1":
        events = events.filter(kind="decision_reported")
    entries = page(request, events, 30)
    attach_case_titles(event.case for event in entries.object_list)
    attach_interpretations(entries.object_list)
    return render_page(request, "activity", {"entries": entries, "q": q, "reported": request.GET.get("reported") == "1"})


@operator_page
@require_http_methods(["GET", "POST"])
def controls(request):
    error = ""
    if request.method == "POST":
        if not (request.user.is_staff or request.user.has_perm("workflow.approve_price")):
            raise PermissionDenied
        action = request.POST.get("action", "")
        enable = request.POST.get("enable", "")
        reason = request.POST.get("reason", "").strip()
        if action not in FLOWS or enable not in ("yes", "no") or not 1 <= len(reason) <= 2000:
            error = "Choose a flow and record the reason or passing regression before changing its state."
        else:
            set_flow(action, enable == "yes", reason, request.user)
            messages.success(request, f"{FLOWS[action]} updated.")
            return redirect("console:controls")
    stored = {f.pk: f for f in FlowControl.objects.filter(pk__in=FLOWS).select_related("updated_by")}
    entries = []
    for key, label in FLOWS.items():
        state = stored.get(key)
        entries.append({"key": key, "label": label, "enabled": state.enabled if state else True, "record": state})
    return render_page(request, "controls", {
        "flows": entries, "error": error,
        "parked": Job.objects.filter(state="parked").order_by("sequence"),
        "changes": ControlEvent.objects.order_by("-created_at", "-pk")[:50],
    }, status=422 if error else 200)


@operator_page
@require_POST
def retry_job(request, pk):
    job = get_object_or_404(Job, pk=pk)
    try:
        retry_parked(job.pk, request.user)
    except ValidationError as exc:
        return render_page(request, "action_error", {"error": exc.messages[0]}, status=409)
    messages.success(request, f"Queued {job.kind} {job.source} for another attempt.")
    return redirect("console:controls")


@operator_page
@require_POST
def question(request, pk, question_id=None):
    p = get_object_or_404(Proposal, pk=pk)
    try:
        if question_id:
            chat.close(pk, request.POST.get("version"), request.user, question_id, request.POST.get("note"))
            messages.success(request, "Question closed. The draft is unchanged.")
        else:
            chat.ask(pk, request.POST.get("version"), request.user, request.POST.get("body"))
            messages.success(request, "Question queued for delivery. The reply will appear in this case.")
    except services.LedgerError as exc:
        return command_failure(request, p, exc)
    return redirect("console:case", pk=p.case_id)
