"use strict";

const draft = document.querySelector("[data-draft]");
if (draft) {
  const customer = draft.elements.customer;
  const address = draft.elements.ship_to;
  const addressOwners = JSON.parse(document.getElementById("address-customers").textContent);
  const rows = Array.from(draft.querySelectorAll("[data-line]"));
  const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

  function showCustomerAddresses() {
    for (const option of address.options) {
      option.hidden = Boolean(option.value) && addressOwners[option.value] !== customer.value;
      option.disabled = option.hidden;
    }
    if (address.value && addressOwners[address.value] !== customer.value) {
      address.value = "";
    }
  }

  function updateTotals() {
    let totalCents = 0;
    let allKnown = rows.length > 0;
    for (const row of rows) {
      const sku = row.querySelector("select").value;
      const quantityInput = row.querySelector("input[name$='-quantity']");
      const quantity = Number(quantityInput.value);
      const proposed = row.querySelector("input[name$='-requested_price']").value;
      const currentReference = draft.dataset.customer === customer.value && row.dataset.product === sku;
      const price = proposed || (currentReference ? row.dataset.price : "");
      const known = price !== "" && Number.isFinite(Number(price)) && Number(price) >= 0 && Number.isInteger(quantity)
        && quantityInput.value !== "" && quantity >= Number(quantityInput.min);
      const cents = known ? Math.round(Number(price) * 100) * quantity : 0;
      row.querySelector("[data-line-total]").textContent = known ? currency.format(cents / 100) : "Pending";
      allKnown = allKnown && known;
      totalCents += cents;
    }
    draft.querySelector("[data-grand-total]").textContent = allKnown ? currency.format(totalCents / 100) : "Pending";
  }

  customer.addEventListener("change", showCustomerAddresses);
  draft.addEventListener("input", updateTotals);
  showCustomerAddresses();
  updateTotals();
}
