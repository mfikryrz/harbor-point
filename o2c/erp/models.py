from decimal import Decimal

from django.db import models
from django.db.models import F, Q


class Customer(models.Model):
    customer_id = models.CharField(primary_key=True, max_length=48)
    name = models.CharField(max_length=200)
    payment_terms = models.CharField(max_length=48)
    credit_limit = models.DecimalField(max_digits=16, decimal_places=2)
    open_balance = models.DecimalField(max_digits=16, decimal_places=2)
    committed_credit = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=32)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(committed_credit__gte=0), name="customer_nonnegative_reservation"),
        ]

    def __str__(self):
        return self.name


class Contact(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="contacts")
    email = models.EmailField(db_index=True)
    name = models.CharField(max_length=200)
    role = models.CharField(max_length=100)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["customer", "email"], name="customer_contact_identity"),
        ]


class Address(models.Model):
    ship_to_id = models.CharField(primary_key=True, max_length=48)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="addresses")
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=500)
    is_default = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class Product(models.Model):
    sku = models.CharField(primary_key=True, max_length=48)
    name = models.CharField(max_length=250)
    category = models.CharField(max_length=100)
    sell_uom = models.CharField(max_length=16)
    pack = models.CharField(max_length=160)
    list_price = models.DecimalField(max_digits=16, decimal_places=2)
    status = models.CharField(max_length=32)
    replaced_by = models.CharField(max_length=48, blank=True)

    def __str__(self):
        return f"{self.sku} · {self.name}"


class ContractPrice(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="contract_prices")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="contract_prices")
    unit_price = models.DecimalField(max_digits=16, decimal_places=2)
    valid_from = models.DateField()
    valid_to = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "product", "valid_from", "valid_to"], name="contract_price_period"
            ),
            models.CheckConstraint(condition=Q(valid_to__gte=F("valid_from")), name="contract_dates_in_order"),
        ]


class Inventory(models.Model):
    product = models.OneToOneField(Product, primary_key=True, on_delete=models.PROTECT, related_name="inventory")
    on_hand = models.PositiveIntegerField()
    allocated = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(allocated__lte=F("on_hand")), name="inventory_within_on_hand"),
        ]

    @property
    def available(self):
        return self.on_hand - self.allocated


class IncomingSupply(models.Model):
    supplier_po = models.CharField(max_length=64)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="incoming_supply")
    qty = models.PositiveIntegerField()
    expected_date = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["supplier_po", "product"], name="incoming_supply_line_identity")
        ]


class SalesOrder(models.Model):
    so_number = models.CharField(primary_key=True, max_length=64)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    ship_to = models.ForeignKey(Address, on_delete=models.PROTECT, related_name="orders")
    customer_po = models.CharField(max_length=128, blank=True, default="", db_index=True)
    order_date = models.DateField()
    requested_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=32, default="OPEN")
    version = models.PositiveIntegerField(default=1)
    # The opening balance already describes the supplied snapshot. Reserve only
    # net increases beyond each imported order's original value.
    credit_baseline = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    reserved_credit = models.DecimalField(max_digits=16, decimal_places=2, default=0)

    def __str__(self):
        return self.so_number


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveIntegerField()
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="order_lines")
    qty_ordered = models.PositiveIntegerField()
    qty_shipped = models.PositiveIntegerField(default=0)
    unit_price = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        ordering = ["line_no"]
        constraints = [
            models.UniqueConstraint(fields=["order", "line_no"], name="sales_order_line_identity"),
            models.CheckConstraint(condition=Q(qty_shipped__lte=F("qty_ordered")), name="shipped_within_order"),
        ]


class CustomerPricePolicy(models.Model):
    """Documented customer-specific delegation, configured by the business."""
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="price_policies")
    reference = models.CharField(max_length=200)
    valid_from = models.DateField()
    valid_to = models.DateField()
    max_line_percent = models.DecimalField(max_digits=5, decimal_places=2)
    max_order_discount = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(valid_to__gte=F("valid_from")), name="price_policy_dates"),
            models.CheckConstraint(
                condition=Q(max_line_percent__gte=0, max_line_percent__lte=100, max_order_discount__gte=0),
                name="price_policy_bounds",
            ),
        ]
