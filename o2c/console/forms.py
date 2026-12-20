from django import forms
from django.core.validators import MinValueValidator

from o2c.erp.models import Address, Customer, Product, SalesOrder


class CustomerChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} · {obj.pk}"


class AddressChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.name} — {obj.address}"


class ProductChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        suffix = "" if obj.status == "ACTIVE" else " (discontinued)"
        return f"{obj.pk} · {obj.name}{suffix}"


class DraftForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    customer = CustomerChoice(queryset=Customer.objects.none(), required=False, empty_label="Select customer")
    ship_to = AddressChoice(queryset=Address.objects.none(), required=False, empty_label="Select destination")
    target_order = forms.ModelChoiceField(
        queryset=SalesOrder.objects.none(), required=False, empty_label="Select existing order",
    )
    customer_po = forms.CharField(max_length=128, required=False, label="Customer PO")
    requested_date = forms.DateField(
        required=False, label="Requested delivery date", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    resolve_reasons = forms.BooleanField(required=False, label="I verified and resolved the open order issues.")
    customer_confirmed = forms.BooleanField(
        required=False,
        label="The customer confirmed changes to the product, delivery date, PO reference or a higher price.",
    )
    note = forms.CharField(
        required=False, max_length=2000, label="Verification note",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "What did you verify, and with whom?"}),
    )

    def __init__(self, *args, action="create", **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = Customer.objects.order_by("name")
        self.fields["ship_to"].queryset = Address.objects.select_related("customer").order_by("customer__name", "name")
        if action in ("revise", "cancel"):
            customer_id = self.data.get("customer") if self.is_bound else self.initial.get("customer")
            self.fields["target_order"].queryset = SalesOrder.objects.filter(customer_id=customer_id, status__in=("OPEN", "PARTIALLY_SHIPPED")).order_by("-order_date", "pk")
        else:
            del self.fields["target_order"]

    def clean(self):
        values = super().clean()
        customer, address = values.get("customer"), values.get("ship_to")
        if address and (not customer or address.customer_id != customer.pk):
            self.add_error("ship_to", "Select a delivery address belonging to this customer.")
        if values.get("resolve_reasons") and not values.get("note"):
            self.add_error("note", "Record your verification before resolving an issue.")
        elif values.get("customer_confirmed") and not values.get("note"):
            self.add_error("note", "Record the customer's confirmation, including who provided it.")
        return values


class DraftLineForm(forms.Form):
    line_id = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)
    remove = forms.BooleanField(required=False, label="Remove from draft")
    product = ProductChoice(queryset=Product.objects.none(), required=False, empty_label="Select SKU")
    quantity = forms.IntegerField(required=False, min_value=0, max_value=2_147_483_647)
    requested_price = forms.DecimalField(
        required=False, min_value=0, max_digits=16, decimal_places=2, label="Proposed unit price",
        widget=forms.NumberInput(attrs={"min": 0, "step": "0.01", "placeholder": "Use ERP price"}),
    )
    resolve_issues = forms.BooleanField(required=False, label="I verified and resolved the issues on this line.")

    def __init__(self, *args, allow_zero=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.order_by("sku")
        if not allow_zero:
            self.fields["quantity"].validators.append(MinValueValidator(1))
            self.fields["quantity"].widget.attrs["min"] = 1

    def clean(self):
        values = super().clean()
        if values.get("remove"):
            return values
        if values.get("resolve_issues"):
            if not values.get("product") and "product" not in self.errors:
                self.add_error("product", "Select a SKU before resolving this line.")
            if values.get("quantity") is None and "quantity" not in self.errors:
                self.add_error("quantity", "Enter the confirmed quantity in ERP selling units.")
        return values


DraftLines = forms.formset_factory(DraftLineForm, extra=0, max_num=50, validate_max=True, absolute_max=50)
