"""Read-only verification of an assessment ERP, including mixed service requests."""
import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from evals.recorded import eval_schema
from evals.replay import ROOT


def inspect_database():
    from o2c.erp.models import Customer, Inventory, SalesOrder, SalesOrderLine
    from o2c.workflow.models import Email, Notification, Proposal

    # Check the accounting from the persisted lines, independently of the commit implementation.
    allocated = Counter()
    for sku, ordered, shipped in SalesOrderLine.objects.exclude(order__status="CANCELLED").values_list(
            "product_id", "qty_ordered", "qty_shipped"):
        allocated[sku] += ordered - shipped
    reserved = Counter()
    for account, amount in SalesOrder.objects.values_list("customer_id", "reserved_credit"):
        reserved[account] += amount
    stock_errors = [row.product_id for row in Inventory.objects.all() if row.allocated != allocated[row.product_id]]
    credit_errors = [row.pk for row in Customer.objects.all() if row.committed_credit != reserved[row.pk]]
    notices = list(Notification.objects.order_by("pk").values_list("proposal__source_email_id", "status"))
    by_source = defaultdict(set)
    for email, evidence in Proposal.objects.filter(action="route").values_list("source_email_id", "evidence"):
        by_source[email].add(evidence.get("intent"))
    required = {"E014": {"onboarding"}, "E018": {"return", "billing"}, "E027": {"complaint"},
                "E028": {"automatic_reply"}, "E029": {"spam"}, "E030": {"billing"}}
    missing = {email: sorted(intents - by_source[email]) for email, intents in required.items()
               if intents - by_source[email]}
    processed = Email.objects.filter(status="processed", case__isnull=False)
    return {
        "processed_emails": processed.filter(simulated_by="").count(),
        "processed_test_emails": processed.exclude(simulated_by="").count(),
        "orders_including_opening_snapshot": SalesOrder.objects.count(),
        "inventory_rows_checked": Inventory.objects.count(), "inventory_mismatches": stock_errors,
        "customer_balances_checked": Customer.objects.count(), "credit_reservation_mismatches": credit_errors,
        "service_routes": {email: sorted(i for i in by_source[email] if i) for email in required},
        "missing_service_routes": missing,
        "simulated_notifications": [{"email": e, "state": state} for e, state in notices],
    }


def main():
    import django
    from django.db import connection
    from dotenv import load_dotenv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", default="public",
                        type=lambda s: "public" if s == "public" else eval_schema(s))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT / ".env.local")
    os.environ["PGOPTIONS"] = f"-c search_path={args.schema}"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    with connection.cursor() as cur:
        cur.execute("SELECT current_schema()")
        if cur.fetchone()[0] != args.schema:
            raise ValueError("Connection schema differs from the requested audit target.")
    data = inspect_database()
    report = json.dumps(data, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report)
    print(report, end="")
    failed = (data["processed_emails"] != 40 or data["inventory_mismatches"]
              or data["credit_reservation_mismatches"] or data["missing_service_routes"])
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
