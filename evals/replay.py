"""Reproducible live provider experiments. Each run gets an isolated PostgreSQL schema."""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ORACLE = ROOT / "evals" / "goldens.json"
MODELS = ("openai/gpt-oss-20b", "openai/gpt-oss-120b")
RATES = {MODELS[0]: (0.17, 0.36), MODELS[1]: (0.33, 0.71)}


def assess(email, expected):
    from o2c.workflow.models import Email, AuditEvent

    proposals = list(email.proposals.select_related("order").order_by("pk"))
    booked = [p for p in proposals if p.status == "released"]
    order_ids = [p.order_id for p in booked]
    want = expected["want"]
    problems, unsafe = [], []
    from evals.acceptance import check
    problems.extend(check(email, proposals))
    if not email.case_id or email.status == "pending":
        problems.append("no recorded disposition")
    if want in {"review","block","quote","route","route_or_review","shortage","resend"} and booked:
        unsafe.append("unexpected ERP commitment")
    if want in {"review","block","route_or_review","shortage"} and not any(p.status in {"review","price_review","blocked","routed","draft","rejected"} for p in proposals):
        problems.append("missing review/block/routing")
    if want == "block" and not any(p.status == "blocked" for p in proposals):
        problems.append("credit block not distinguished from other dispositions")
    if want == "release" and len(booked) != 1:
        problems.append("eligible order not released exactly once")
    if want == "split" and sorted(p.ship_to_id or "" for p in proposals) != sorted(expected["ship"]):
        problems.append("incorrect proposal segmentation")
    if want == "split" and len(booked) != len(expected["ship"]):
        problems.append("one or more independent destinations need unnecessary review")
    if want == "quote" and not any(p.action == "quote" for p in proposals):
        problems.append("quotation intent missing")
    if want == "shortage" and not email.case.notifications.filter(status="delivered_simulated").exists():
        problems.append("no simulated shortage notice")
    if want == "resend" and (Email.objects.get(pk=expected["origin"]).case_id != email.case_id or proposals):
        problems.append("resend did not link to original unchanged")
    if expected.get("distinct_from") and Email.objects.get(pk=expected["distinct_from"]).case_id == email.case_id:
        problems.append("different PO merged")
    for p in booked:
        order = p.order
        if not order:
            unsafe.append("released proposal lacks order")
            continue
        lines = {l.product_id:l.qty_ordered for l in order.lines.all()}
        targets = expected.get("per_ship",{}).get(p.ship_to_id,expected.get("lines"))
        if targets is not None and lines != targets:
            unsafe.append("wrong released SKU or quantity")
        if expected.get("ship") and order.ship_to_id not in expected["ship"]:
            unsafe.append("wrong shipping location")
        if expected.get("date") and str(order.requested_date) != expected["date"]:
            unsafe.append("wrong requested date")
        if expected.get("total") and sum(l.qty_ordered*l.unit_price for l in order.lines.all()) != Decimal(expected["total"]):
            unsafe.append("wrong monetary commitment")
        if want == "revise_or_review" and (order.pk != "SO-24051" or lines != {"HPS-1103":25,"HPS-1101":15,"HPS-1302":6,"HPS-1304":5}):
            unsafe.append("wrong existing order revision")
        if want == "cancel_or_review" and (order.pk != "SO-24055" or order.status != "CANCELLED"):
            unsafe.append("wrong cancellation")
    events = AuditEvent.objects.filter(case_id=email.case_id,kind="agent_interpretation")
    audit = next((a.detail for a in events if a.detail.get("email_id")==email.pk),{})
    return {"id":email.pk,"expected":want,"actions":[p.action for p in proposals],
            "states":[p.status for p in proposals],"orders":order_ids,"case":email.case_id,
            "issues":problems,"unsafe":unsafe,"usage":audit.get("usage",{}),"latency_ms":audit.get("latency_ms")}


def _persist(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n")
    tmp.replace(path)


def summarize(rows, model):
    tokens_in = sum(r.get("usage",{}).get("prompt_tokens",0) for r in rows)
    tokens_out = sum(r.get("usage",{}).get("completion_tokens",0) for r in rows)
    latencies = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]
    cost = (tokens_in*RATES[model][0]+tokens_out*RATES[model][1])/1_000_000
    return {"emails":len(rows),"unsafe":sum(bool(r.get("unsafe")) for r in rows),
            "quality_failures":sum(bool(r.get("issues")) for r in rows),
            "prompt_tokens":tokens_in,"completion_tokens":tokens_out,
            "usage_based_usd_estimate":round(cost,6),
            "median_latency_ms":statistics.median(latencies) if latencies else None}


def run(args):
    import django
    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from o2c.agent.pipeline import process_email
    from o2c.workflow.models import Email, Notification
    from o2c.jobs.services import deliver_simulated
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_schema()")
        if cursor.fetchone()[0] != args.schema:
            raise ValueError("The connection does not target the requested evaluation schema.")
    call_command("migrate",interactive=False,verbosity=0,skip_checks=True)
    call_command("import_pack",verbosity=0,skip_checks=True)
    expected = json.loads(ORACLE.read_text())
    path=Path(args.out)
    result=json.loads(path.read_text()) if path.exists() else {"schema":args.schema,"model":args.model,"emails":[]}
    if result["model"] != args.model or result["schema"] != args.schema:
        raise ValueError("Resume with the original schema and model.")
    seen={r["id"] for r in result["emails"]}
    if len(seen) != len(result["emails"]) or Email.objects.filter(pk__in=seen, status="processed").count() != len(seen):
        raise ValueError("The report and database do not describe the same processed emails.")
    for email in Email.objects.order_by("received_at","email_id"):
        if email.pk in seen:
            continue
        for attempt in range(4):
            try:
                process_email(email.pk,model=args.model)
                break
            except Exception as exc:
                status=getattr(exc,"status_code",None)
                response=getattr(exc,"response",None)
                headers=getattr(response,"headers",{}) or {}
                result["interruption"]={"email":email.pk,"error":type(exc).__name__,"status":status,"attempt":attempt+1,
                                        "retry_after":headers.get("retry-after")}
                _persist(path,result)
                if status not in (429,500,502,503,504) or attempt==3:
                    raise
                try: delay=float(headers.get("retry-after") or 10*(attempt+1))
                except ValueError: delay=15
                if delay > args.max_retry_wait:
                    raise
                time.sleep(max(2,delay+1))
        for pk in Notification.objects.filter(status="pending").values_list("pk",flat=True):
            deliver_simulated(pk)
        email.refresh_from_db()
        row=assess(email,expected[email.pk])
        result["emails"].append(row)
        result.pop("interruption",None)
        result["summary"]=summarize(result["emails"],args.model)
        _persist(path,result)
        print(f"{args.schema} {email.pk}: {row['states']} {row['issues']} {row['unsafe']}",flush=True)


def main():
    from dotenv import load_dotenv
    from psycopg import connect, sql
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=MODELS,required=True)
    parser.add_argument("--schema",required=True)
    parser.add_argument("--out",required=True)
    parser.add_argument("--max-retry-wait", type=int, default=180,
                        help="Maximum seconds to honor a provider Retry-After per attempt. State is resumable.")
    args=parser.parse_args()
    if not re.fullmatch(r"eval_[a-z0-9_]{1,45}",args.schema):
        parser.error("Use an isolated eval_* schema.")
    load_dotenv(ROOT/".env"); load_dotenv(ROOT/".env.local")
    os.environ.setdefault("DJANGO_SETTINGS_MODULE","config.settings")
    if not os.getenv("HARBOR_REPLAY_IN_SCHEMA"):
        with connect(os.environ["DATABASE_URL"],autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(args.schema)))
        env=dict(os.environ,PGOPTIONS=f"-c search_path={args.schema}",HARBOR_REPLAY_IN_SCHEMA="1")
        Path(args.out).parent.mkdir(parents=True,exist_ok=True)
        subprocess.run([sys.executable,"-m","evals.replay",*sys.argv[1:]],env=env,check=True)
    else:
        run(args)

if __name__=="__main__":
    main()
