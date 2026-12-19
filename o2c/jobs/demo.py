"""Tables and PostgreSQL restore rules for a measured reviewer snapshot."""
from collections import defaultdict

from django.core import serializers
from django.core.management.color import no_style
from django.db import connection
from psycopg import sql

from o2c.erp.models import Address, Contact, ContractPrice, Customer, IncomingSupply, Inventory, Product, SalesOrder, SalesOrderLine
from o2c.workflow.models import AuditEvent, Case, Email, Notification, PackImport, Proposal, ProposalLine

TABLES = (PackImport, Customer, Contact, Address, Product, ContractPrice, Inventory, IncomingSupply,
          SalesOrder, SalesOrderLine, Case, Email, Proposal, ProposalLine, AuditEvent, Notification)

# These ERP rows have no inbound foreign keys. The pack uses business identities,
# while each independent PostgreSQL database assigns its own integer row IDs.
BUSINESS_KEYS = {
    Contact: ("customer", "email"),
    ContractPrice: ("customer", "product", "valid_from", "valid_to"),
    IncomingSupply: ("supplier_po", "product"),
    SalesOrderLine: ("order", "line_no"),
}
INSERT_ONLY = {Case, Proposal, ProposalLine, AuditEvent, Notification}


def restore_rows(rows):
    """Preserve recorded timestamps and case IDs. Import one typed batch per table."""
    batches = defaultdict(list)
    for item in serializers.deserialize("python", rows):
        batches[type(item.object)].append(item.object)

    with connection.cursor() as cursor:
        for model in TABLES:
            if not batches[model]:
                continue
            meta = model._meta
            fields = [f for f in meta.concrete_fields if model not in BUSINESS_KEYS or f != meta.pk]
            columns = [sql.Identifier(f.column) for f in fields]
            statement = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                sql.Identifier(meta.db_table), sql.SQL(", ").join(columns),
                sql.SQL(", ").join(sql.Placeholder() for _ in fields),
            )
            if model not in INSERT_ONLY:
                keys = BUSINESS_KEYS.get(model, (meta.pk.name,))
                key_columns = [sql.Identifier(meta.get_field(key).column) for key in keys]
                updates = [sql.SQL("{} = EXCLUDED.{}").format(col, col)
                           for field, col in zip(fields, columns) if field.name not in keys]
                statement += sql.SQL(" ON CONFLICT ({}) DO UPDATE SET {}").format(
                    sql.SQL(", ").join(key_columns), sql.SQL(", ").join(updates))
            values = [[f.get_db_prep_save(getattr(obj, f.attname), connection) for f in fields]
                      for obj in batches[model]]
            cursor.executemany(statement, values)
        for statement in connection.ops.sequence_reset_sql(no_style(), TABLES):
            cursor.execute(statement)
