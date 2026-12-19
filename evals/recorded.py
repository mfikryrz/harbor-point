"""Exercise current business policy using previously observed, source-bound extraction results.

This command creates a fresh eval_* PostgreSQL schema. Each recorded extraction is
bound to its original email, source digest, model and prompt version. No model is called.
"""

import argparse
import json
import os
import re
from pathlib import Path

from evals.replay import MODELS, ORACLE, ROOT, assess, summarize


def eval_schema(value):
    if not re.fullmatch(r"eval_[a-z0-9_]{1,45}", value):
        raise argparse.ArgumentTypeError("Use an isolated eval_* PostgreSQL schema.")
    return value


def write_json(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


def load_from_schema(db, schema, model, include_original_trace=False):
    from psycopg import sql

    rows = db.execute(
        sql.SQL("""
        SELECT email_id, prompt_version, source_digest, extraction->'data'
        FROM {}.agent_inferencecheckpoint
        WHERE model = %s AND extraction IS NOT NULL
        ORDER BY email_id
        """).format(sql.Identifier(schema)),
        (model,),
    )
    entries = {}
    for email_id, prompt_version, source_digest, data in rows:
        if email_id in entries:
            raise ValueError(f"Multiple original extractions for {email_id}.")
        entries[email_id] = {"prompt_version": prompt_version, "source_digest": source_digest, "data": data}
    if include_original_trace:
        audits = db.execute(sql.SQL("""
            SELECT detail FROM {}.workflow_auditevent
            WHERE kind='agent_interpretation' AND detail->>'model'=%s
        """).format(sql.Identifier(schema)), (model,))
        for (detail,) in audits:
            entry = entries[detail["email_id"]]
            if entry["prompt_version"] != detail["prompt_version"] or not detail.get("calls"):
                raise ValueError("The live inference audit does not match its checkpoint.")
            fields = ("step", "prompt_tokens", "completion_tokens", "latency_ms")
            entry["original_calls"] = [{k: c[k] for k in fields} for c in detail["calls"]]
            entry["original_tools"] = detail["tools"]
    return {"type": "recorded_model_extractions", "source_schema": schema, "model": model, "emails": entries}


class RecordedProvider:
    def __init__(self, recording, retain_trace=False):
        if recording.get("type") != "recorded_model_extractions":
            raise ValueError("Unrecognized extraction recording.")
        self.recording = recording
        self.retain_trace = retain_trace

    def interpret(self, email, inspect_erp):
        from o2c.agent.provider import inference_source, source_digest
        from o2c.agent.schema import AgentResult, Interpretation

        original = self.recording["emails"][email.pk]
        digest = source_digest(email, inference_source(email))
        if digest != original["source_digest"]:
            raise ValueError(f"Recorded extraction source does not match {email.pk}.")
        trace = original["original_calls"] if self.retain_trace else []
        if self.retain_trace and not any(call["prompt_tokens"] > 0 for call in trace):
            raise ValueError(f"Missing original provider measurements for {email.pk}.")
        return AgentResult(
            interpretation=Interpretation.model_validate(original["data"]),
            model=self.recording["model"],
            prompt_version=original["prompt_version"],
            calls=trace,
            tools=[
                *(original["original_tools"] if self.retain_trace else []),
                {
                    "name": "recorded_extraction",
                    "source_schema": self.recording["source_schema"],
                    "source_digest": digest,
                    "type": "release_replay" if self.retain_trace else "policy_replay",
                    "new_inference_calls": 0,
                }
            ],
        )


def paired_note_consequences(email_id, provider):
    """Run the source variant and the note-removed variant from the same ERP state."""
    from django.db import transaction
    from o2c.agent.pipeline import process_email
    from o2c.agent.provider import business_text, inference_source, source_digest
    from o2c.erp.models import Customer, Inventory, SalesOrder
    from o2c.workflow.models import Email

    outcomes = []
    digests = []
    for remove_note in (False, True):
        with transaction.atomic():
            email = Email.objects.get(pk=email_id)
            if email.case_id:
                raise ValueError("A paired check requires an unprocessed email.")
            normalized = business_text(email)
            if normalized == email.body:
                raise ValueError("The source must contain a removable administrative note.")
            if remove_note:
                email.body = normalized
                email.save(update_fields=["body"])
            digests.append(source_digest(email, inference_source(email)))
            credit_before = dict(Customer.objects.values_list("pk", "committed_credit"))
            stock_before = dict(Inventory.objects.values_list("pk", "allocated"))
            orders_before = SalesOrder.objects.count()
            case = process_email(email.pk, provider=provider)
            proposals = []
            for p in case.proposals.select_related("order").order_by("pk"):
                lines = (
                    [
                        {"sku": l.product_id, "qty": l.qty_ordered, "price": str(l.unit_price)}
                        for l in p.order.lines.order_by("product_id")
                    ]
                    if p.order_id
                    else []
                )
                proposals.append(
                    {
                        "action": p.action,
                        "status": p.status,
                        "case_intent": case.intent,
                        "ship_to": p.ship_to_id,
                        "customer": p.customer_id,
                        "approved_price_version": p.price_approved_version,
                        "expected_date": p.requested_date.isoformat() if p.requested_date else None,
                        "released_lines": lines,
                        "reserved_credit": str(p.order.reserved_credit) if p.order_id else None,
                    }
                )
            outcomes.append(
                {
                    "proposals": proposals,
                    "new_order_count": SalesOrder.objects.count() - orders_before,
                    "credit_delta": {
                        k: str(v - credit_before[k])
                        for k, v in Customer.objects.values_list("pk", "committed_credit")
                        if credit_before[k] != v
                    },
                    "allocation_delta": {
                        k: v - stock_before[k]
                        for k, v in Inventory.objects.values_list("pk", "allocated")
                        if stock_before[k] != v
                    },
                    "notifications": list(case.notifications.values_list("status", flat=True)),
                    "audit_kinds": list(case.events.order_by("pk").values_list("kind", flat=True)),
                }
            )
            transaction.set_rollback(True)
    if digests[0] != digests[1]:
        raise ValueError("Adding the administrative note changed the model input.")
    return {
        "email": email_id,
        "source_digest_annotated": digests[0],
        "source_digest_clean": digests[1],
        "same_erp_effects": outcomes[0] == outcomes[1],
        "annotated": outcomes[0],
        "clean": outcomes[1],
    }


def run(recording, schema, out, retain_trace=False):
    from django.core.management import call_command
    from django.db import connection
    from o2c.agent.pipeline import process_email
    from o2c.jobs.services import deliver_simulated
    from o2c.workflow.models import Email, Notification

    with connection.cursor() as cur:
        cur.execute("SELECT current_schema()")
        if cur.fetchone()[0] != schema:
            raise ValueError("Django connection is not isolated to the new replay schema.")
    call_command("migrate", interactive=False, verbosity=0, skip_checks=True)
    call_command("import_pack", verbosity=0, skip_checks=True)
    expected = json.loads(ORACLE.read_text())
    if set(expected) != set(recording["emails"]) or set(expected) != set(
        Email.objects.values_list("pk", flat=True)
    ):
        raise ValueError("Recorded extraction, oracle and imported inbox identities must match.")
    provider = RecordedProvider(recording, retain_trace)
    result = {
        "type": "release_replay" if retain_trace else "policy_replay",
        "schema": schema,
        "model": recording["model"],
        "source_schema": recording["source_schema"],
        "source_prompt_versions": sorted({r["prompt_version"] for r in recording["emails"].values()}),
        "new_inference_calls": 0,
        "emails": [],
    }
    for email in Email.objects.order_by("received_at", "email_id"):
        if email.pk == "E012":  # A named assessment test, never used by the application.
            result["paired_e012"] = paired_note_consequences(email.pk, provider)
        process_email(email.pk, provider=provider)
        for pk in Notification.objects.filter(status="pending").values_list("pk", flat=True):
            deliver_simulated(pk)
        email.refresh_from_db()
        row = assess(email, expected[email.pk])
        if not retain_trace:
            row["latency_ms"] = None
        result["emails"].append(row)
    result["summary"] = summarize(result["emails"], recording["model"])
    if retain_trace:
        result["measurement_basis"] = "Tokens and latency belong to the original live calls in source_schema."
    write_json(out, result)
    print(json.dumps({"type": result["type"], "schema": schema, **result["summary"]}))


def main():
    import django
    from dotenv import load_dotenv
    from psycopg import connect, sql

    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--source-schema", type=eval_schema)
    src.add_argument("--source-recording", type=Path)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--schema", type=eval_schema, required=True, help="New, unused destination schema.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--write-recording", type=Path)
    parser.add_argument("--retain-live-trace", action="store_true",
                        help="Attach the original call metrics and tool evidence when publishing a reviewed demo.")
    args = parser.parse_args()
    if args.out.exists() or (args.write_recording and args.write_recording.exists()):
        parser.error("Output exists. Choose a new path to preserve the original evidence.")
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT / ".env.local")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    with connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        if args.source_schema:
            recording = load_from_schema(db, args.source_schema, args.model, args.retain_live_trace)
        else:
            recording = json.loads(args.source_recording.read_text())
        if not recording["emails"] or recording["model"] != args.model:
            parser.error("Missing original extractions or mismatched original model.")
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(args.schema)))
    if args.write_recording:
        write_json(args.write_recording, recording)
    os.environ["PGOPTIONS"] = f"-c search_path={args.schema}"
    django.setup()
    run(recording, args.schema, args.out, args.retain_live_trace)


if __name__ == "__main__":
    main()
