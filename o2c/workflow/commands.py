import hashlib
import json
from dataclasses import dataclass

from django.core.serializers.json import DjangoJSONEncoder

from o2c.erp.models import Contact
from o2c.workflow.models import AuditEvent, Proposal

EDITABLE = {"draft", "review", "price_review", "blocked"}


class LedgerError(Exception):
    def __init__(self, code, message, **detail):
        super().__init__(message)
        self.code = code
        self.detail = detail


def source_accounts(proposal):
    if not proposal.source_email_id:
        return set()
    return set(Contact.objects.filter(email__iexact=proposal.source_email.sender).values_list(
        "customer_id", flat=True,
    ))


def can_operate(user):
    return bool(user and user.is_authenticated and user.is_active and (
        user.is_staff or user.has_perm("workflow.operate") or user.has_perm("workflow.approve_price")
    ))


def can_simulate(user):
    return bool(user and user.is_authenticated and user.is_active
                and user.has_perm("workflow.simulate_email") and not can_operate(user))


def log_event(case, kind, actor="agent", detail=None, proposal=None, command_key=None):
    fields = dict(case=case, proposal=proposal, kind=kind, actor=str(actor), detail=detail or {})
    if command_key:
        return AuditEvent.objects.get_or_create(command_key=command_key, defaults=fields)[0]
    return AuditEvent.objects.create(**fields)


@dataclass
class Command:
    proposal: Proposal
    key: str
    actor: str
    fingerprint: str
    replay: bool

    def finish(self, kind, detail=None, *, actor=None):
        self.proposal.version += 1
        self.proposal.save()
        log_event(self.proposal.case, kind, actor or self.actor, {
            **(detail or {}), "request_fingerprint": self.fingerprint,
            "proposal_version": self.proposal.version,
        }, self.proposal, self.key)
        return self.proposal


def begin(proposal_id, version, user, operation, payload=None, *, automatic=False, special_price=False):
    """Call inside transaction.atomic; take the proposal lock before reading its command history."""
    if not (user is None and automatic) and not can_operate(user):
        raise LedgerError("forbidden", "An authenticated operations user is required.")
    if special_price and not user.has_perm("workflow.approve_price"):
        raise LedgerError("forbidden", "Special price approval permission is required.")
    actor = "agent" if user is None else f"operator:{user.get_username()}"
    try:
        version = int(version)
        proposal = Proposal.objects.select_for_update().get(pk=proposal_id)
    except Proposal.DoesNotExist as exc:
        raise LedgerError("invalid", "The proposal does not exist.") from exc
    except (TypeError, ValueError) as exc:
        raise LedgerError("invalid", "A valid proposal version is required.") from exc
    key = f"proposal:{proposal.pk}:v{version}:{operation}"
    material = json.dumps([actor, payload], cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(material.encode()).hexdigest()
    prior = AuditEvent.objects.filter(command_key=key).first()
    if prior and prior.detail.get("request_fingerprint") == fingerprint:
        return Command(proposal, key, actor, fingerprint, True)
    if prior or version != proposal.version:
        raise LedgerError("conflict", "The proposal changed. Reload its latest version before continuing.")
    if operation in {"release", "submit_price", "approve_price"} and proposal.questions.filter(closed_at=None).exists():
        raise LedgerError("conflict", "Review the open customer question before making a commitment.")
    return Command(proposal, key, actor, fingerprint, False)


def ensure_editable(proposal):
    if proposal.status not in EDITABLE:
        raise LedgerError("policy", "This proposal already has a final disposition.")
