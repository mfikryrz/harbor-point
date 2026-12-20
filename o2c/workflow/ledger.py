"""Atomic ERP mutations. All callers lock proposal before order, customer, and sorted inventory rows."""
from collections import Counter
from decimal import Decimal

from django.db import transaction

from o2c.erp.models import Address, Customer, Inventory, Product, SalesOrder, SalesOrderLine
from o2c.workflow.commands import LedgerError, begin, ensure_editable, source_accounts
from o2c.workflow.pricing import assess_price, reference_price


def _snapshot(order):
    return {
        "order": order.pk, "version": order.version, "status": order.status,
        "customer": order.customer_id, "ship_to": order.ship_to_id,
        "reserved_credit": f"{order.reserved_credit:.2f}",
        "lines": [{
            "line_no": row.line_no, "sku": row.product_id, "quantity": row.qty_ordered,
            "shipped": row.qty_shipped, "price": str(row.unit_price),
        } for row in order.lines.order_by("line_no")],
    }


def _amount(rows):
    return sum((Decimal(row["price"]) * row["quantity"] for row in rows), Decimal("0"))


def _outstanding(rows):
    quantities = Counter()
    for row in rows:
        quantities[row["sku"]] += row["quantity"] - row["shipped"]
    return quantities


def _stock_and_credit(customer, order, before, after, *, cancel=False, create=False):
    old = _outstanding(before)
    new = Counter() if cancel else _outstanding(after)
    changes = {sku: new[sku] - old[sku] for sku in sorted(old.keys() | new.keys()) if new[sku] != old[sku]}
    # Every worker locks inventory in the same order. Incoming supply is never on-hand stock.
    stocks = {row.product_id: row for row in Inventory.objects.select_for_update().filter(
        product_id__in=changes
    ).order_by("product_id")}
    if set(stocks) != set(changes):
        raise LedgerError("unavailable", "An inventory record is missing. Availability cannot be verified.")
    for sku, delta in changes.items():
        row = stocks[sku]
        if delta > row.available:
            raise LedgerError("stock", f"{sku} requires {delta} additional selling units; {row.available} available.",
                              sku=sku, needed=delta, available=row.available)
        if row.allocated + delta < 0:
            raise LedgerError("unavailable", "Recorded allocations do not reconcile with this order.")
    reservation = Decimal("0") if cancel else max(Decimal("0"), _amount(after) - order.credit_baseline)
    committed = customer.committed_credit - order.reserved_credit + reservation
    if committed < 0:
        raise LedgerError("unavailable", "The credit reservation ledger does not reconcile.")
    increases_exposure = create or reservation > order.reserved_credit or any(delta > 0 for delta in changes.values())
    if increases_exposure and (customer.status != "ACTIVE" or customer.open_balance + committed > customer.credit_limit):
        raise LedgerError("credit", f"Cannot release against account status {customer.status} and "
                          f"exposure {customer.open_balance + committed:.2f} / {customer.credit_limit:.2f} USD.")
    for sku, delta in changes.items():
        row = stocks[sku]
        row.allocated += delta
        row.save(update_fields=["allocated"])
    customer.committed_credit = committed
    customer.save(update_fields=["committed_credit"])
    order.reserved_credit = reservation
    return changes


def _replace_lines(order, rows):
    # Candidate rows are derived exclusively from a version-checked ERP order, not raw request data.
    existing = {line.line_no: line for line in order.lines.select_for_update()}
    for row in rows:
        line = existing.pop(row["line_no"], None) or SalesOrderLine(order=order, line_no=row["line_no"])
        line.product_id = row["sku"]
        line.qty_ordered = row["quantity"]
        line.qty_shipped = row["shipped"]
        line.unit_price = row["price"]
        line.save()
    for line in existing.values():
        if line.qty_shipped:
            raise LedgerError("policy", "A shipped line must be preserved.")
        line.delete()


def _priced_lines(proposal, before, automatic, order_status):
    draft = list(proposal.lines.select_related("product").order_by("pk"))
    if not draft:
        raise LedgerError("invalid", "Add at least one resolved order line.")
    if len({line.product_id for line in draft}) != len(draft):
        raise LedgerError("invalid", "Resolve repeated or unresolved products before release.")
    if any(line.issues for line in draft):
        raise LedgerError("invalid", "Resolve the flagged order lines and record the supporting evidence.")
    rows = [dict(row) for row in before]
    next_line = max((r["line_no"] for r in rows), default=0) + 1
    has_override = False
    for line in draft:
        if line.product is None or line.quantity is None:
            raise LedgerError("invalid", "Every order line needs a product and a whole selling-unit quantity.")
        existing = [r for r in rows if r["sku"] == line.product_id]
        if len(existing) > 1:
            raise LedgerError("policy", "This revision has several matching sales order lines.")
        old = existing[0] if existing else None
        if old is None and line.quantity <= 0:
            raise LedgerError("invalid", "A new line requires a positive whole selling-unit quantity.")
        if old and line.quantity < old["shipped"]:
            raise LedgerError("policy", f"{line.product_id} already has {old['shipped']} shipped units.")
        if old is None and proposal.action == "revise" and (automatic or order_status == "PARTIALLY_SHIPPED"):
            raise LedgerError("policy", "Adding a new line to an existing order needs review on an open order.")
        if line.product.status != "ACTIVE" and (not old or line.quantity > old["quantity"]):
            raise LedgerError("policy", f"{line.product_id} is unavailable for sale ({line.product.status}).")
        reference = reference_price(proposal, line)
        if line.unit_price is not None and line.unit_price != reference:
            raise LedgerError("conflict", "A reference price changed. Refresh the proposal before release.")
        price = line.requested_price if line.requested_price is not None else reference
        if price < 0:
            raise LedgerError("invalid", "Negative item prices are not supported.")
        if price != reference:
            has_override = True
            if automatic or proposal.price_approved_version != proposal.version or not proposal.price_approved_by:
                raise LedgerError("price", "A price exception needs approval for this exact draft version.")
        if old:
            if old["shipped"] and price != Decimal(old["price"]):
                raise LedgerError("policy", "A change cannot alter prices on shipped units.")
            old.update(quantity=line.quantity, price=str(price))
        else:
            rows.append({"line_no": next_line, "sku": line.product_id, "quantity": line.quantity,
                         "shipped": 0, "price": str(price)})
            next_line += 1
    if not sum(r["quantity"] for r in rows):
        raise LedgerError("policy", "Use the cancellation workflow to remove an entire order.")
    if has_override and proposal.price_approved_by.startswith("policy:"):
        from o2c.jobs.services import automation_enabled
        decision = assess_price(proposal)
        if not automation_enabled("price") or not decision["eligible"] or (
            proposal.price_approved_by != "policy:" + decision["policy"]
        ):
            raise LedgerError("price", "The recorded price delegation is no longer valid.")
    return rows


def _get_target(proposal):
    if not proposal.target_order_id:
        raise LedgerError("invalid", "Identify the sales order to change.")
    order = SalesOrder.objects.select_for_update().get(pk=proposal.target_order_id)
    if order.customer_id != proposal.customer_id or order.ship_to_id != proposal.ship_to_id:
        raise LedgerError("policy", "The selected order belongs to a different customer or destination.")
    if proposal.customer_po and proposal.customer_po.strip().casefold() != order.customer_po.strip().casefold():
        raise LedgerError("policy", "The buyer's PO does not match the selected sales order.")
    if order.version != proposal.target_version:
        raise LedgerError("conflict", "The sales order has changed since this revision was prepared.")
    if order.status not in ("OPEN", "PARTIALLY_SHIPPED"):
        raise LedgerError("policy", f"An order with status {order.status} cannot be changed.")
    if proposal.action == "revise" and proposal.requested_date and proposal.requested_date != order.requested_date:
        raise LedgerError("policy", "This line revision cannot change the order's delivery date. Confirm the delivery terms.")
    return order


def _check_duplicate(proposal):
    if not proposal.customer_po.strip():
        return
    orders = SalesOrder.objects.filter(customer_id=proposal.customer_id, customer_po__iexact=proposal.customer_po.strip())
    for order in orders:
        # Different destinations on this same request legitimately share a PO.
        if order.ship_to_id == proposal.ship_to_id or not order.result_proposals.filter(
            case_id=proposal.case_id, action="create",
        ).exists():
            raise LedgerError("duplicate", f"Customer PO {proposal.customer_po} is already recorded on {order.pk}.")


@transaction.atomic
def release(proposal_id, version, user=None):
    cmd = begin(proposal_id, version, user, "release", automatic=True)
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    automatic = user is None
    ensure_editable(p)
    if p.action not in ("create", "revise", "cancel"):
        raise LedgerError("policy", "Only an order, revision, or cancellation can change the ERP.")
    if p.status == "price_review":
        raise LedgerError("price", "The price exception is waiting for special approval.")
    if p.reasons:
        raise LedgerError("invalid", "Resolve the outstanding review reasons before release.")
    if automatic:
        from o2c.jobs.services import automation_enabled
        if (p.status != "draft" or p.action == "cancel" or (p.source_email_id and p.source_email.simulated_by)
                or not automation_enabled(p.action)):
            raise LedgerError("policy", "This action requires an operator decision.")
    if not p.customer_id or not p.ship_to_id:
        raise LedgerError("invalid", "A verified customer and destination are required.")
    if not Address.objects.filter(pk=p.ship_to_id, customer_id=p.customer_id).exists():
        raise LedgerError("policy", "The destination does not belong to the selected customer.")
    accounts = source_accounts(p)
    if accounts and p.customer_id not in accounts:
        raise LedgerError("identity", "The source sender is not registered to the selected customer.")
    if accounts != {p.customer_id} and (automatic or p.evidence.get("verified_customer_id") != p.customer_id):
        raise LedgerError("identity", "Record customer identity verification before placing this order.")
    if p.requested_date and p.requested_date < p.business_date and p.action != "cancel":
        raise LedgerError("date", "The requested delivery date is in the past.")
    order = _get_target(p) if p.action != "create" else None
    customer = Customer.objects.select_for_update().get(pk=p.customer_id)
    if order is None:
        _check_duplicate(p)
        order = SalesOrder(so_number=f"SO-HP-{p.pk:08d}", customer=customer, ship_to_id=p.ship_to_id,
                           customer_po=p.customer_po.strip(), order_date=p.business_date,
                           requested_date=p.requested_date, status="OPEN")
        if SalesOrder.objects.filter(pk=order.pk).exists():
            raise LedgerError("conflict", "A sales order already uses this number.")
        before = None
    else:
        if order.status == "PARTIALLY_SHIPPED" and (automatic or p.action == "cancel"):
            raise LedgerError("policy", "Only reviewed changes to unshipped units may alter a partially shipped order.")
        before = _snapshot(order)
    old_lines = before["lines"] if before else []
    cancelling = p.action == "cancel"
    desired = old_lines if cancelling else _priced_lines(p, old_lines, automatic, order.status)
    changes = _stock_and_credit(customer, order, old_lines, desired, cancel=cancelling, create=before is None)
    if cancelling:
        order.status = "CANCELLED"
    if before:
        order.version += 1
    order.save()
    if not cancelling:
        _replace_lines(order, desired)
    p.order = order
    p.status = "released"
    event = {"create": "order_released", "revise": "order_revised", "cancel": "order_cancelled"}[p.action]
    return cmd.finish(event, {
        "before": before, "after": _snapshot(order), "inventory_deltas": changes,
        "total_usd": str(_amount(desired)) if not cancelling else "0.00",
        "customer_commitment": str(customer.committed_credit), "price_approved_by": p.price_approved_by,
    })


@transaction.atomic
def undo_revision(proposal_id, version, user, note=""):
    cmd = begin(proposal_id, version, user, "undo_revision", note)
    if cmd.replay:
        return cmd.proposal
    p = cmd.proposal
    if p.action != "revise" or p.status != "released" or not p.order_id:
        raise LedgerError("policy", "Only an applied revision can be undone.")
    order = SalesOrder.objects.select_for_update().get(pk=p.order_id)
    customer = Customer.objects.select_for_update().get(pk=order.customer_id)
    event = p.events.filter(kind="order_revised").order_by("-pk").first()
    if not event or _snapshot(order) != event.detail.get("after") or order.status not in ("OPEN", "PARTIALLY_SHIPPED"):
        raise LedgerError("conflict", "The order or shipment changed after this revision. Review its current state.")
    previous = event.detail["before"]["lines"]
    current = event.detail["after"]["lines"]
    before_quantities, after_quantities = _outstanding(current), _outstanding(previous)
    increases = [sku for sku, qty in after_quantities.items() if qty > before_quantities[sku]]
    if Product.objects.filter(pk__in=increases).exclude(status="ACTIVE").exists():
        raise LedgerError("policy", "Undo would allocate a product that can no longer be sold.")
    changes = _stock_and_credit(customer, order, current, previous)
    _replace_lines(order, previous)
    order.version += 1
    order.save()
    p.status = "reverted"
    return cmd.finish("revision_reverted", {
        "reverses_event": event.pk, "before": event.detail["after"], "after": _snapshot(order),
        "inventory_deltas": changes, "operator_note": note,
    })


def new_order_obstacles(proposal, lines, total):
    """Read-only guidance for the operator. The transaction still locks and rechecks ERP rows."""
    if proposal.action != "create" or not proposal.customer_id:
        return []
    result = []
    customer = proposal.customer
    if customer.status != "ACTIVE":
        result.append("Account on credit hold. Credit control must release the hold.")
    elif total is not None:
        remaining = customer.credit_limit - customer.open_balance - customer.committed_credit
        if total > remaining:
            result.append(f"Order exceeds the remaining credit of USD {remaining:,.2f}. Contact credit control.")
    if proposal.requested_date and proposal.requested_date < proposal.business_date:
        result.append("The requested date has passed. Confirm a new delivery date.")
    totals = Counter()
    for line in lines:
        if not line.product_id:
            continue
        if line.product.status != "ACTIVE":
            result.append(f"{line.product_id} is discontinued. Confirm an active replacement with the buyer.")
        if line.product_id in totals:
            result.append(f"Combine the duplicate lines for {line.product_id}.")
        totals[line.product_id] += line.quantity or 0
    stocks = Inventory.objects.in_bulk(totals.keys())
    for sku, qty in totals.items():
        if sku not in stocks:
            result.append(f"Stock for {sku} is unavailable. Check the ERP record.")
        elif qty > stocks[sku].available:
            result.append(f"{sku} needs {qty} selling units. Only {stocks[sku].available} are available now.")
    try:
        _check_duplicate(proposal)
    except LedgerError as exc:
        result.append(str(exc))
    return result
