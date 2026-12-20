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
    let allKnown = rows.some(row => !row.querySelector("[name$='-remove']").checked);
    for (const row of rows) {
      const removed = row.querySelector("[name$='-remove']").checked;
      row.classList.toggle("removed", removed);
      if (removed) {
        row.querySelector("[data-line-total]").textContent = "Excluded";
        continue;
      }
      const quantityInput = row.querySelector("input[name$='-quantity']");
      const quantity = Number(quantityInput.value);
      const pack = row.querySelector("[data-pack]").textContent.match(/^(\d+) (bags|boxes|rolls|napkins|cups|containers|liners|packs)\b/);
      row.querySelector("[data-physical]").textContent = pack && Number.isInteger(quantity) && quantity > 0
        ? (Number(pack[1]) * quantity).toLocaleString("en-US") + " " + pack[2] + " in total" : "";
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
  function showRequirements() {
    const adds = rows.some(row => !row.querySelector("[name$='-line_id']").value && !row.querySelector("[name$='-remove']").checked);
    const removes = rows.some(row => row.querySelector("[name$='-line_id']").value && row.querySelector("[name$='-remove']").checked);
    const needsNote = adds || removes || draft.querySelector("input[type=checkbox]:checked") || draft.querySelector("blockquote");
    const hint = draft.querySelector("[data-note-help]");
    hint.textContent = adds || removes
      ? "Required for adding or removing items — check customer confirmation and record what the buyer confirmed."
      : needsNote ? "Verification note required. Record who confirmed the details and what changed."
      : "Record your evidence when resolving issues, changing identity or updating prices.";
    hint.classList.toggle("issue-text", Boolean(needsNote));
  }

  draft.querySelector("[data-add-line]")?.addEventListener("click", () => {
    const count = draft.elements["lines-TOTAL_FORMS"];
    const template = document.getElementById("new-line");
    const row = template.content.firstElementChild.cloneNode(true);
    for (const item of row.querySelectorAll("[id],[name],[for]")) {
      for (const attr of ["id", "name", "for"]) {
        if (item.hasAttribute(attr)) item.setAttribute(attr, item.getAttribute(attr).replaceAll("__prefix__", count.value));
      }
    }
    count.value = String(Number(count.value) + 1);
    draft.querySelector("[data-no-items]")?.remove();
    template.before(row);
    rows.push(row);
    configure(row);
    showRequirements();
    row.querySelector("select").focus();
    if (rows.length >= 50) draft.querySelector("[data-add-line]").disabled = true;
  });
  draft.addEventListener("change", () => { updateTotals(); showRequirements(); });
  showCustomerAddresses();
  showRequirements();
  function configure(row) {
    row.querySelector("select").addEventListener("change", () => refreshReference(row));
    if (!row.dataset.price) refreshReference(row);
  }
  rows.forEach(configure);
  updateTotals();
  const error = draft.querySelector(".errorlist");
  if (error) { error.tabIndex = -1; error.focus(); }
  window.addEventListener("pageshow", event => {
    if (event.persisted) rows.forEach(refreshReference);
  });
}

// Only poll the transient queue step. Never discard an in-progress operator edit.
document.querySelectorAll("[data-refresh]").forEach(link => {
  let remaining = 6;
  let changed = false;
  document.addEventListener("input", () => { changed = true; }, {once: true});
  async function check() {
    if (changed || !link.isConnected || !remaining--) return;
    try {
      const response = await fetch(location.href, {cache: "no-store"});
      if (!response.ok || response.redirected) return;
      const doc = new DOMParser().parseFromString(await response.text(), "text/html");
      const waiting = [...doc.querySelectorAll("[data-refresh]")].some(item => item.dataset.refresh === link.dataset.refresh);
      if (!waiting && !changed) {
        location.reload();
        return;
      }
    } catch { /* The ordinary refresh link remains available. */ }
    setTimeout(check, 3000);
  }
  setTimeout(check, 2000);
});

// Keep the selected address readable even when a narrow native select clips it.
const simSender = document.querySelector(".sim-compose select[name=sender]");
if (simSender) {
  const address = document.querySelector(".sender-address");
  const showAddress = () => { address.textContent = simSender.value; };
  simSender.addEventListener("change", showAddress);
  window.addEventListener("pageshow", showAddress);
  showAddress();
}
