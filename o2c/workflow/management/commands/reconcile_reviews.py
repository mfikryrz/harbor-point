"""Append corrections to untouched drafts after a source-grounding upgrade."""

from decimal import Decimal
import re

from django.core.management.base import BaseCommand
from django.db import transaction

from o2c.agent.grounding import REPEAT, extra_variant, price_excerpt
from o2c.agent.proposals import _line
from o2c.agent.provider import business_text
from o2c.agent.tools import ERPTools
from o2c.workflow.commands import log_event
from o2c.workflow.models import Proposal


def reconcile(p):
    body = business_text(p.source_email)
    sources = p.evidence.get("lines", [])
    lines = list(p.lines.order_by("pk"))
    if len(sources) != len(lines) or p.questions.exists() or p.price_approved_by:
        return []
    updates = []
    if (
        p.action == "revise"
        and not p.target_order_id
        and REPEAT.search(body)
        and not re.search(r"\b(amend|revise|change|modify|cancel|update)\b", body, re.I)
    ):
        p.action = "create"
        p.evidence.update(intent="order", summary=body)
        p.reasons = [r for r in p.reasons if r != "Confirm the single existing order to change."]
        p.case.intent = "order"
        p.case.save(update_fields=["intent"])
        updates.append("Treat the repeat request as a new order. Preserve the extra item for verification.")
    for line, source in zip(lines, sources):
        extended = price_excerpt(source.get("source"), body)
        if extended and line.requested_price is None and line.unit_price and Decimal(extended[1]) > 0:
            line.requested_price = Decimal(extended[1])
            line.issues = [
                i for i in line.issues if i != "Requested unit price cannot be verified from this line."
            ]
            source["source"] = extended[0]
            line.save(update_fields=["requested_price", "issues"])
            updates.append(
                f"{line.product_id} · Customer requested USD {line.requested_price} against ERP {line.unit_price}."
            )
            if (
                len(re.findall(r"\$\d+", body)) == 1
                and "%" not in body
                and line.requested_price != line.unit_price
            ):
                p.reasons = [
                    r
                    for r in p.reasons
                    if r != "Reconcile the customer's stated commercial terms before release."
                ]
    if len(lines) == 1 and (extra := extra_variant(body, [s["source"] for s in sources])):
        item = _line(extra, ERPTools(p.source_email), body, p.target_order, p.action)
        p.lines.create(
            product=item.product,
            description=item.description,
            quantity=item.quantity,
            unit_price=item.unit_price,
            requested_price=item.requested_price,
            issues=item.issues,
        )
        sources.append(item.details)
        p.evidence.update(summary=body, quotes=[body])
        updates.append(f"Added the omitted variant for review · {extra.evidence}.")
    if updates:
        p.version += 1
        p.save()
        log_event(
            p.case,
            "source_rechecked",
            proposal=p,
            detail={"corrections": updates, "proposal_version": p.version},
            command_key=f"recheck:{p.pk}:source-v1",
        )
    return updates


class Command(BaseCommand):
    help = "Recheck source evidence in first-version, unresolved drafts. Preview by default."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **opts):
        drafts = (
            Proposal.objects.select_for_update()
            .filter(
                status="review",
                action__in=("create", "revise"),
                version=1,
                source_email__isnull=False,
                order__isnull=True,
            )
            .order_by("pk")
        )
        for p in drafts:
            if changes := reconcile(p):
                self.stdout.write(f"{p.source_email_id} #{p.pk} · {len(changes)} corrections")
        if not opts["apply"]:
            transaction.set_rollback(True)
