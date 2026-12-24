"use strict";

const cart = document.querySelector(".cart");
const rows = document.querySelector("#rows");
const statusLine = cart.querySelector("[role=status]");
const reset = document.querySelector("#reset");
const rupees = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2 });
const lines = new Map();
let catalog;
let items = {};
let busy = true;
let revision = 0;

function money(paise) {
  const gap = catalog.compact ? "" : "\u00a0";
  return "₹" + gap + rupees.format(paise / 100);
}

function node(tag, text, className) {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  return el;
}

function control(label, text, sku, action) {
  const el = node("button", text, action === "remove" ? "link" : "step");
  el.type = "button";
  el.setAttribute("aria-label", label + " " + catalog.products[sku].name);
  el.onclick = () => change(action, sku);
  return el;
}

function addLine(sku) {
  const product = catalog.products[sku];
  const row = node("div", "", "row");
  row.dataset.testid = "line-" + sku;
  const top = node("div", "", "line-top");
  const name = node("strong", product.name, "name");
  const unit = node("span", money(product.paise), "unit");
  unit.dataset.testid = "unit";
  top.append(name, unit);
  const controls = node("div", "", "controls");
  const less = control("Decrease", "−", sku, "decrement");
  const count = node("span", "", "count");
  count.dataset.testid = "quantity";
  const more = control("Increase", "+", sku, "add");
  controls.append(less, count, more, control("Remove", "Remove", sku, "remove"));
  row.append(top, controls);
  rows.append(row);
  lines.set(sku, { row, less, count, more });
}

function render(subtotal) {
  rows.querySelector(".empty")?.remove();
  for (const sku of Object.keys(catalog.products)) {
    const n = items[sku] || 0;
    const add = document.querySelector("#" + sku + " button");
    add.disabled = n === 3;
    if (!n) {
      lines.get(sku)?.row.remove();
      lines.delete(sku);
      continue;
    }
    if (!lines.has(sku)) addLine(sku);
    const { count, less, more } = lines.get(sku);
    count.textContent = String(n);
    less.disabled = n === 1;
    more.disabled = n === 3;
  }
  if (!lines.size) rows.append(node("p", "Your cart is empty.", "empty"));
  reset.disabled = !lines.size && subtotal === 0;
  cart.querySelector("[data-testid=subtotal]").textContent = money(subtotal);
  cart.dataset.revision = String(revision);
}

async function change(action, sku = null) {
  if (busy) return;
  busy = true;
  cart.setAttribute("aria-busy", "true");
  statusLine.textContent = "Updating cart…";
  try {
    const response = await fetch("/cart", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, sku, items }),
    });
    if (!response.ok) throw new Error("Update rejected");
    const snapshot = await response.json();
    items = snapshot.items;
    revision += 1;
    render(snapshot.subtotal);
    statusLine.textContent = action === "remove"
      ? catalog.products[sku].name + " removed."
      : "Cart updated.";
  } catch {
    statusLine.textContent = "Cart update failed. Try again.";
  } finally {
    cart.setAttribute("aria-busy", "false");
    busy = false;
  }
}

async function start() {
  const response = await fetch("/catalog");
  if (!response.ok) throw new Error("Catalog unavailable");
  catalog = await response.json();
  for (const [sku, product] of Object.entries(catalog.products)) {
    const card = document.getElementById(sku);
    card.querySelector(".price").textContent = money(product.paise);
    const add = card.querySelector("button");
    add.setAttribute("aria-label", "Add " + product.name);
    add.onclick = () => change("add", sku);
  }
  reset.onclick = () => change("reset");
  render(0);
  statusLine.textContent = "";
  cart.setAttribute("aria-busy", "false");
  busy = false;
}

start().catch(() => {
  statusLine.textContent = "Catalog unavailable. Reload to try again.";
  cart.setAttribute("aria-busy", "false");
});
