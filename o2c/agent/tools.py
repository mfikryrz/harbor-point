"""Account-scoped, read-only ERP tools. Pricing and release checks share ledger services."""

from __future__ import annotations

from decimal import Decimal
import re

from o2c.erp.models import Contact, Customer, Inventory, Product, SalesOrder
from o2c.agent.catalog import Catalog, SKU, identity_words, normal, words


def lookup_customer(sender):
    matches = list(Contact.objects.select_related("customer").filter(email__iexact=sender)[:2])
    if len(matches) == 1:
        return matches[0].customer, matches[0], []
    domain = sender.rpartition("@")[2]
    candidates = (
        list(
            Customer.objects.filter(contacts__email__iendswith=f"@{domain}")
            .distinct()
            .order_by("pk")
            .values("customer_id", "name")[:5]
        )
        if domain
        else []
    )
    return None, None, candidates


def find_orders(customer, *, business_date, reference=None):
    if not customer:
        return []
    orders = SalesOrder.objects.filter(customer=customer, order_date__lte=business_date)
    if reference:
        from django.db.models import Q

        orders = orders.filter(Q(so_number__iexact=reference) | Q(customer_po__iexact=reference))
    return list(orders.order_by("-order_date", "-so_number").prefetch_related("lines__product")[:4])


def order_summary(order):
    return {
        "so": order.pk,
        "po": order.customer_po,
        "ship_to": order.ship_to_id,
        "status": order.status,
        "requested_date": str(order.requested_date or ""),
        "lines": [
            {"sku": line.product_id, "ordered": line.qty_ordered, "shipped": line.qty_shipped}
            for line in order.lines.all()
        ],
    }


class ERPTools:
    """One invocation uses trusted sender identity. Models cannot specify another customer."""

    def __init__(self, email):
        self.email = email
        self.customer, self.contact, self.customer_candidates = lookup_customer(email.sender)
        self.catalog = Catalog(Product.objects.order_by("sku"))
        self.addresses = list(self.customer.addresses.order_by("pk")) if self.customer else []
        self.history = None

    def past(self):
        if self.history is None:
            self.history = find_orders(self.customer, business_date=self.email.business_date)
        return self.history

    def inspect(self, products, include_history):
        customer = self.customer
        return {
            "customer": {"id": customer.pk, "name": customer.name} if customer else None,
            "registered_contact": bool(self.contact),
            "addresses": [
                {"id": a.pk, "name": a.name, "address": a.address, "default": a.is_default}
                for a in self.addresses
            ],
            "matches": [
                {
                    "query": query,
                    "candidates": self.catalog.resolve(
                        query, next(iter(SKU.findall(query)), None)
                    ).evidence(),
                }
                for query in products
            ],
            "history": [order_summary(o) for o in self.past()] if include_history else [],
        }

    def destination(self, destination):
        if not self.addresses:
            return None, "Verify the customer and delivery address."
        if not destination:
            matches = [a for a in self.addresses if a.is_default]
            return (matches[0], "") if len(matches) == 1 else (None, "No unique default delivery address.")
        common = (
            set.intersection(*(words(a.name + " " + a.address) for a in self.addresses))
            if len(self.addresses) > 1
            else set()
        )
        q = identity_words(destination) - common - {"deliver", "delivery", "street", "our", "at", "to", "the"}
        scored = [(len(q & words(a.name + " " + a.address)), a) for a in self.addresses]
        best = max(score for score, _ in scored)
        matches = [a for score, a in scored if score == best]
        if len(matches) == 1 and (
            best or normal(destination) in normal(matches[0].name + " " + matches[0].address)
        ):
            return matches[0], ""
        return None, f"Unverified delivery destination: {destination}."

    def named_sites(self, text):
        """Match trusted ship-to aliases that actually occur in the message."""
        source = normal(text)
        results = []
        for site in self.addresses:
            aliases = [site.name, site.address.split(",", 1)[0], *re.findall(r"\(([^)]+)\)", site.address)]
            if " - " in site.name:
                aliases.append(site.name.split(" - ", 1)[1])
            else:
                # Harborview Hotel and Harborview Conference Center share their
                # brand prefix. "Conference Center" is a meaningful site alias.
                names = site.name.split()
                account = self.customer.name.split()
                while names and account and names[0].casefold() == account[0].casefold():
                    names.pop(0)
                    account.pop(0)
                if names:
                    aliases.append(" ".join(names))
            aliases = {normal(a) for a in aliases if a and normal(a) != normal(self.customer.name)}
            if any(re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", source) for a in aliases if len(a) >= 3):
                results.append(site)
        return results

    def verified_destination(self, request, source, target=None):
        if not self.addresses:
            return None, "Verify the customer and delivery address."
        supplied = request.destination
        predicted = next((a for a in self.addresses if a.pk == supplied), None)
        if predicted is None and supplied:
            predicted, _ = self.destination(supplied)
        scoped = self.named_sites(request.evidence)
        all_sites = self.named_sites(source)
        candidates = scoped if len(scoped) == 1 else all_sites
        if len(candidates) == 1:
            selected = candidates[0]
            if predicted and predicted.pk != selected.pk:
                return selected, "Predicted destination conflicts with the ship-to named in the source."
            return selected, ""
        if len(candidates) > 1:
            if predicted in candidates and supplied:
                return predicted, ""
            return None, "The email names multiple locations; assign this order to one destination."
        if target and not supplied:
            return target.ship_to, ""
        default, problem = self.destination(None)
        # A sole registered address or nickname in the model's output can come
        # from ERP context. It does not prove that a customer asked to move sites.
        if supplied and (not predicted or not default or predicted.pk != default.pk):
            return None, f"Confirm the proposed destination '{supplied}' against the original message."
        if re.search(
            r"\b(?:deliver(?:y)?|ship(?:ping)?) to (?:the |our )?(?!each club\b|each location\b|default\b|usual\b|same\b)[A-Za-z0-9]",
            source,
            re.I,
        ):
            return default, "The delivery instruction does not identify a verified ship-to location."
        return default, problem

    def target(self, request):
        references = [r for r in (request.order_number, request.customer_po) if r]
        matches = [
            find_orders(self.customer, business_date=self.email.business_date, reference=r)
            for r in references
        ]
        if not matches or any(len(group) != 1 for group in matches):
            return None
        if len({group[0].pk for group in matches}) != 1:
            return None
        return matches[0][0]


def check_availability(product):
    inventory = Inventory.objects.filter(product=product).first()
    if inventory is None:
        return None
    return {
        "available": inventory.available,
        "incoming": [
            {"quantity": row.qty, "expected": row.expected_date.isoformat()}
            for row in product.incoming_supply.order_by("expected_date")
        ],
    }


def check_credit(customer):
    if not customer:
        return None
    return {
        "status": customer.status,
        "limit": str(customer.credit_limit),
        "open_balance": str(customer.open_balance),
        "new_commitments": str(customer.committed_credit),
    }


def conversion(quantity, unit, product, explicit_sku):
    """Convert only integral selling units supported by explicit ERP pack information."""
    if quantity is None:
        return None, "Quantity was not provided."
    qty = Decimal(str(quantity))
    if not qty.is_finite() or qty != qty.to_integral_value() or qty < 0 or qty > 2147483647:
        return None, "A bounded whole-number quantity is required."
    qty = int(qty)
    if not product:
        return qty, ""
    if unit == "unspecified" and explicit_sku:
        return qty, ""
    if (unit == "case" and product.sell_uom == "CS") or (unit == "each" and product.sell_uom == "EA"):
        return qty, ""
    if unit == "caja" and product.sell_uom == "CS" and "box" not in product.pack.casefold():
        return qty, ""
    if unit == "roll" and product.sell_uom == "EA" and re.search(r"^1\s+roll", product.pack, re.I):
        return qty, ""
    if unit in ("box", "roll") and product.sell_uom == "CS":
        noun = "box(?:es)?" if unit == "box" else "rolls?"
        pack = re.match(r"(\d+)\s+" + noun + r"\b", product.pack, re.I)
        if pack and int(pack[1]) > 0 and qty % int(pack[1]) == 0:
            return qty // int(pack[1]), ""
    return None, f"Confirm '{unit}' against selling unit {product.sell_uom} and pack '{product.pack}'."
