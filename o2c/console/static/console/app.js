"use strict";

const draft = document.querySelector("[data-draft]");
if (draft) {
  const customer = draft.elements.customer;
  const address = draft.elements.ship_to;
  const targetOrder = draft.elements.target_order;
  const addressOwners = JSON.parse(document.getElementById("address-customers").textContent);
  const rows = Array.from(draft.querySelectorAll("[data-line]"));
  const requests = new WeakMap();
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
      const quantityInput = row.querySelector("input[name$='-quantity']");
      const quantity = Number(quantityInput.value);
      const proposed = row.querySelector("input[name$='-requested_price']").value;
      const price = proposed || row.dataset.price;
      const known = price !== "" && Number.isFinite(Number(price)) && Number(price) >= 0 && Number.isInteger(quantity)
        && quantityInput.value !== "" && quantity >= Number(quantityInput.min);
      const cents = known ? Math.round(Number(price) * 100) * quantity : 0;
      row.querySelector("[data-line-total]").textContent = known ? currency.format(cents / 100) : "Pending";
      allKnown = allKnown && known;
      totalCents += cents;
    }
    draft.querySelector("[data-grand-total]").textContent = allKnown ? currency.format(totalCents / 100) : "Pending";
  }

  async function refreshReference(row) {
    requests.get(row)?.abort();
    const sku = row.querySelector("select").value;
    const label = row.querySelector("[data-reference]");
    const pack = row.querySelector("[data-pack]");
    pack.textContent = "—";
    row.dataset.price = "";
    updateTotals();
    if (!customer.value || !sku) {
      label.textContent = !customer.value ? "Select a customer" : "Select a product";
      return;
    }

    label.textContent = "Checking…";
    const request = new AbortController();
    requests.set(row, request);
    const query = new URLSearchParams({customer: customer.value, sku});
    if (targetOrder) query.set("target_order", targetOrder.value);
    try {
      const response = await fetch(draft.dataset.referenceUrl + "?" + query, {signal: request.signal});
      const result = await response.json();
      if (request.signal.aborted) return;
      if (!response.ok || result.price == null) {
        label.textContent = result.error || "Price unavailable";
        return;
      }
      row.dataset.price = result.price;
      label.textContent = currency.format(result.price) + "/" + result.unit;
      pack.textContent = result.pack || "—";
      updateTotals();
    } catch {
      if (!request.signal.aborted) label.textContent = "Price unavailable. Reselect to retry.";
    }
  }

  customer.addEventListener("change", () => {
    showCustomerAddresses();
    if (targetOrder) targetOrder.value = "";
    rows.forEach(refreshReference);
  });
  targetOrder?.addEventListener("change", () => rows.forEach(refreshReference));
  draft.addEventListener("input", event => {
    if (event.target.matches("input[type=number]")) updateTotals();
  });
  showCustomerAddresses();
  for (const row of rows) {
    row.querySelector("select").addEventListener("change", () => refreshReference(row));
    if (!row.dataset.price) refreshReference(row);
  }
  updateTotals();
  window.addEventListener("pageshow", event => {
    if (event.persisted) rows.forEach(refreshReference);
  });
}
