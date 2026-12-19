import hashlib
import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.db import transaction

from o2c.erp.models import (
    Address, Contact, ContractPrice, Customer, IncomingSupply, Inventory,
    Product, SalesOrder, SalesOrderLine,
)
from o2c.workflow.models import Email, PackImport


@dataclass(frozen=True)
class ImportResult:
    digest: str
    counts: dict
    created: bool


def _load_rows(source, contents):
    source.row_factory = sqlite3.Row
    counts = {}

    def copy(model, table, convert):
        records = [model(**convert(dict(row))) for row in source.execute(f"SELECT * FROM {table}")]
        model.objects.bulk_create(records)
        counts[table] = len(records)
        return records

    copy(Customer, "customers", lambda row: {
        **row, "credit_limit": Decimal(row["credit_limit"]), "open_balance": Decimal(row["open_balance"]),
    })
    copy(Contact, "customer_contacts", lambda row: {**row, "email": row["email"].strip().lower()})
    copy(Address, "ship_to_addresses", lambda row: {
        **row, "is_default": bool(int(row["is_default"])),
    })
    copy(Product, "products", lambda row: {
        **row, "list_price": Decimal(row["list_price"]), "replaced_by": row["replaced_by"] or "",
    })
    copy(ContractPrice, "customer_prices", lambda row: {
        "customer_id": row["customer_id"], "product_id": row["sku"], "unit_price": Decimal(row["unit_price"]),
        "valid_from": date.fromisoformat(row["valid_from"]), "valid_to": date.fromisoformat(row["valid_to"]),
    })

    def stock(row):
        on_hand, allocated = int(row["on_hand"]), int(row["allocated"])
        if on_hand - allocated != int(row["available"]):
            raise ValueError(f"Inconsistent opening availability for {row['sku']}")
        return {"product_id": row["sku"], "on_hand": on_hand, "allocated": allocated}

    copy(Inventory, "inventory", stock)
    copy(IncomingSupply, "incoming_supply", lambda row: {
        "supplier_po": row["supplier_po"], "product_id": row["sku"], "qty": int(row["qty"]),
        "expected_date": date.fromisoformat(row["expected_date"]),
    })
    orders = copy(SalesOrder, "sales_orders", lambda row: {
        **row, "customer_po": row["customer_po"] or "",
        "order_date": date.fromisoformat(row["order_date"]),
        "requested_date": date.fromisoformat(row["requested_date"]) if row["requested_date"] else None,
    })
    lines = copy(SalesOrderLine, "sales_order_lines", lambda row: {
        "order_id": row["so_number"], "line_no": int(row["line_no"]), "product_id": row["sku"],
        "qty_ordered": int(row["qty_ordered"]), "qty_shipped": int(row["qty_shipped"]),
        "unit_price": Decimal(row["unit_price"]),
    })
    opening_values = defaultdict(Decimal)
    for line in lines:
        opening_values[line.order_id] += line.unit_price * line.qty_ordered
    for order in orders:
        order.credit_baseline = opening_values[order.pk]
    SalesOrder.objects.bulk_update(orders, ["credit_baseline"])

    emails = []
    for raw in contents.splitlines():
        if not raw.strip():
            continue
        item = json.loads(raw)
        received = datetime.fromisoformat(item["received_at"])
        if received.utcoffset() is None:
            raise ValueError(f"Email {item['email_id']} lacks its source timezone")
        emails.append(Email(
            email_id=item["email_id"], received_at=received, business_date=received.date(),
            sender=item["from_email"].strip().lower(), sender_name=item.get("from_name", ""),
            recipient=item["to"], subject=item["subject"], body=item["body"],
            attachments=item.get("attachments", []),
        ))
    Email.objects.bulk_create(emails)
    counts["emails"] = len(emails)
    return counts


def load_pack(path):
    """Atomically seed one operational database; never replace a live snapshot."""
    with ZipFile(path) as archive:
        db_bytes = archive.read("harbor_point_data_pack/erp.sqlite")
        inbox_bytes = archive.read("harbor_point_data_pack/emails.jsonl")
    digest = hashlib.sha256(hashlib.sha256(db_bytes).digest() + inbox_bytes).hexdigest()
    with transaction.atomic():
        marker, created = PackImport.objects.get_or_create(slot="erp-inbox", defaults={"digest": digest})
        if not created:
            if marker.digest != digest:
                raise ValueError("This database already contains a different snapshot; use a fresh evaluation database.")
            return ImportResult(digest, marker.counts, False)
        if Customer.objects.exists() or Email.objects.exists():
            raise ValueError("The target database already contains untracked ERP or inbox data.")
        # Read a private temporary copy in immutable read-only mode. Some Python
        # SQLite builds do not expose Connection.deserialize().
        with TemporaryDirectory() as directory:
            local = Path(directory, "snapshot.sqlite")
            local.write_bytes(db_bytes)
            source = sqlite3.connect(local.as_uri() + "?immutable=1&mode=ro", uri=True)
            try:
                counts = _load_rows(source, inbox_bytes)
            finally:
                source.close()
        marker.counts = counts
        marker.save(update_fields=["counts"])
        return ImportResult(digest, counts, True)
