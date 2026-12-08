/* Group 11 Shop - minimal UI that talks only to the REST API. */
const API = (window.API_BASE || "") + "/api";
const state = { customer: null, products: [], cart: null, tab: "shop", lastNotifCount: null };

// ------------------------------------------------------------------ helpers
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (v) => Number(v).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " TL";
const time = (iso) => new Date(iso).toLocaleString("en-GB", { dateStyle: "short", timeStyle: "medium" });
const COLORS = ["#2f5bea", "#1f8a4c", "#b7791f", "#6b46c1", "#c53030", "#0f7c8a", "#d15b2a", "#3b4a6b"];

function toast(msg, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

async function api(path, options = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    ...options,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error || { message: `HTTP ${res.status}` };
    let msg = err.message;
    if (err.code === "validation_error" && err.details) {
      msg += " " + Object.entries(err.details).map(([k, v]) => `${k}: ${[].concat(v).join(" ")}`).join(" · ");
    }
    throw Object.assign(new Error(msg), { code: err.code, details: err.details });
  }
  return data;
}

const store = {
  get() { try { return JSON.parse(localStorage.getItem("g11-customer")); } catch { return null; } },
  set(v) { try { v ? localStorage.setItem("g11-customer", JSON.stringify(v)) : localStorage.removeItem("g11-customer"); } catch {} },
};

// ------------------------------------------------------------------ auth
function renderUser() {
  const box = $("#userBox");
  if (!state.customer) { box.innerHTML = ""; return; }
  box.innerHTML = `
    <button class="bell" id="bell" title="Notifications">🔔<span class="dot hidden" id="bellDot"></span></button>
    <span><strong>${esc(state.customer.full_name)}</strong><br><small class="muted">${esc(state.customer.email)}</small></span>
    <button class="ghost" id="logout">Sign out</button>`;
  $("#logout").onclick = () => { store.set(null); state.customer = null; showLogin(); };
  $("#bell").onclick = () => switchTab("orders");
}

function showLogin() {
  renderUser();
  $("#loginView").classList.remove("hidden");
  document.querySelectorAll(".tab").forEach((t) => t.classList.add("hidden"));
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  $("#loginError").textContent = "";
  try {
    state.customer = await api("/customers/", { method: "POST", body: { full_name: form.get("full_name"), email: form.get("email") } });
    store.set(state.customer);
    $("#loginView").classList.add("hidden");
    start();
  } catch (err) { $("#loginError").textContent = err.message; }
});

// ------------------------------------------------------------------ tabs
function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${tab}`));
  refreshTab();
}
document.querySelectorAll("#tabs button").forEach((b) => (b.onclick = () => {
  if (!state.customer && b.dataset.tab !== "messaging") return showLogin();
  $("#loginView").classList.add("hidden");
  switchTab(b.dataset.tab);
}));

function refreshTab() {
  if (state.tab === "shop") { loadProducts(); loadCart(); }
  if (state.tab === "orders") { loadMyOrders(); loadNotifications(); }
  if (state.tab === "admin") loadAllOrders();
  if (state.tab === "messaging") loadMessaging();
}

// ------------------------------------------------------------------ products
async function loadProducts() {
  const q = $("#search").value.trim();
  try {
    state.products = await api("/products/" + (q ? `?search=${encodeURIComponent(q)}` : ""));
    renderProducts();
  } catch (err) { toast(err.message, "error"); }
}
let searchTimer;
$("#search").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadProducts, 250); });

function renderProducts() {
  const el = $("#products");
  if (!state.products.length) { el.innerHTML = `<p class="empty">No products found.</p>`; return; }
  el.innerHTML = state.products.map((p) => {
    const stockCls = p.stock === 0 ? "out" : p.stock <= 5 ? "low" : "";
    const stockTxt = p.stock === 0 ? "Out of stock" : `${p.stock} in stock`;
    const initials = p.name.split(" ").map((w) => w[0]).join("").slice(0, 2);
    return `<div class="card product">
      <div class="thumb" style="background:${COLORS[p.id % COLORS.length]}">${esc(initials)}</div>
      <h3>${esc(p.name)}</h3>
      <p>${esc(p.description)}</p>
      <div class="price">${money(p.price)}</div>
      <div class="stock ${stockCls}">${stockTxt}</div>
      <div class="add-row">
        <input type="number" min="1" max="99" value="1" id="qty-${p.id}" aria-label="Quantity">
        <button class="primary" data-add="${p.id}">Add to cart</button>
      </div>
    </div>`;
  }).join("");
  el.querySelectorAll("[data-add]").forEach((b) => (b.onclick = () => addToCart(+b.dataset.add)));
}

// ------------------------------------------------------------------ cart
async function loadCart() {
  try { state.cart = await api(`/customers/${state.customer.id}/cart/`); renderCart(); }
  catch (err) { toast(err.message, "error"); }
}

async function addToCart(productId) {
  const quantity = parseInt($(`#qty-${productId}`).value, 10);
  try {
    state.cart = await api(`/customers/${state.customer.id}/cart/items/`, { method: "POST", body: { product_id: productId, quantity } });
    renderCart();
    toast("Added to cart", "ok");
  } catch (err) { toast(err.message, "error"); }
}

async function setQty(itemId, quantity) {
  try {
    state.cart = quantity < 1
      ? await api(`/customers/${state.customer.id}/cart/items/${itemId}/`, { method: "DELETE" })
      : await api(`/customers/${state.customer.id}/cart/items/${itemId}/`, { method: "PATCH", body: { quantity } });
    renderCart();
  } catch (err) { toast(err.message, "error"); }
}

function renderCart() {
  const c = state.cart;
  $("#cartCount").textContent = c.item_count;
  $("#cartTotal").textContent = money(c.total);
  $("#checkoutBtn").disabled = !c.items.length;
  $("#cartItems").innerHTML = c.items.length ? c.items.map((i) => `
    <div class="cart-item">
      <span class="name">${esc(i.product.name)}</span><strong>${money(i.subtotal)}</strong>
      <span class="qty">
        <button data-q="${i.id}" data-v="${i.quantity - 1}" aria-label="Decrease">−</button>
        ${i.quantity}
        <button data-q="${i.id}" data-v="${i.quantity + 1}" aria-label="Increase">+</button>
        <span class="muted small">× ${money(i.product.price)}</span>
      </span>
      <button class="link-danger" data-q="${i.id}" data-v="0">Remove</button>
    </div>`).join("") : `<p class="empty">Your cart is empty.</p>`;
  $("#cartItems").querySelectorAll("[data-q]").forEach((b) => (b.onclick = () => setQty(+b.dataset.q, +b.dataset.v)));
}

$("#checkoutBtn").onclick = async () => {
  const btn = $("#checkoutBtn");
  btn.disabled = true;
  try {
    const order = await api("/orders/", { method: "POST", body: { customer_id: state.customer.id, shipping_address: $("#address").value } });
    toast(`Order #${order.id} placed (${order.status}). Waiting for SQS confirmation…`, "ok");
    $("#address").value = "";
    loadCart(); loadProducts();
  } catch (err) { toast(err.message, "error"); btn.disabled = false; }
};

// ------------------------------------------------------------------ orders
function orderCard(o, adminMode) {
  const actions = adminMode && o.allowed_next_statuses.length
    ? `<div class="actions">${o.allowed_next_statuses.map((s) => `<button class="ghost" data-order="${o.id}" data-status="${s}">→ ${s}</button>`).join("")}</div>`
    : "";
  return `<div class="card order">
    <div class="order-head">
      <strong>Order #${o.id}</strong>
      <span class="badge ${o.status}">${o.status}</span>
    </div>
    <div class="muted small">${time(o.created_at)} · ${esc(o.customer_email)} · ${esc(o.shipping_address)}</div>
    <ul>${o.items.map((i) => `<li>${i.quantity} × ${esc(i.product_name)} — ${money(i.subtotal)}</li>`).join("")}</ul>
    <div class="order-head"><strong>${money(o.total_amount)}</strong>${actions}</div>
  </div>`;
}

async function loadMyOrders() {
  try {
    const orders = await api(`/orders/?customer_id=${state.customer.id}`);
    $("#myOrders").innerHTML = orders.length ? orders.map((o) => orderCard(o, false)).join("") : `<p class="empty">No orders yet.</p>`;
  } catch (err) { toast(err.message, "error"); }
}

async function loadAllOrders() {
  const s = $("#statusFilter").value;
  try {
    const orders = await api("/orders/" + (s ? `?status=${s}` : ""));
    const el = $("#allOrders");
    el.innerHTML = orders.length ? orders.map((o) => orderCard(o, true)).join("") : `<p class="empty">No orders.</p>`;
    el.querySelectorAll("[data-order]").forEach((b) => (b.onclick = () => changeStatus(+b.dataset.order, b.dataset.status)));
  } catch (err) { toast(err.message, "error"); }
}
$("#statusFilter").onchange = loadAllOrders;

async function changeStatus(orderId, status) {
  try {
    await api(`/orders/${orderId}/status/`, { method: "PATCH", body: { status } });
    toast(`Order #${orderId} → ${status}. Event sent to SQS.`, "ok");
    loadAllOrders();
  } catch (err) { toast(err.message, "error"); }
}

// ------------------------------------------------------------------ notifications
async function loadNotifications(silent = false) {
  if (!state.customer) return;
  try {
    const list = await api(`/customers/${state.customer.id}/notifications/`);
    const unread = list.filter((n) => !n.is_read).length;
    const dot = $("#bellDot");
    if (dot) { dot.textContent = unread; dot.classList.toggle("hidden", !unread); }
    if (state.lastNotifCount !== null && list.length > state.lastNotifCount) toast("🔔 " + list[0].message);
    state.lastNotifCount = list.length;
    if (state.tab === "orders") {
      $("#notifications").innerHTML = list.length ? list.map((n) => `
        <div class="notif ${n.is_read ? "" : "unread"}">${esc(n.message)}
          <small>${n.type} · ${time(n.created_at)} · SQS ${esc(n.sqs_message_id)}</small></div>`).join("")
        : `<p class="empty">No notifications yet.</p>`;
    }
  } catch (err) { if (!silent) toast(err.message, "error"); }
}
$("#markRead").onclick = async () => { await api(`/customers/${state.customer.id}/notifications/`, { method: "POST" }); loadNotifications(); };

// ------------------------------------------------------------------ messaging monitor
async function loadMessaging() {
  try {
    const m = await api("/messaging/status/");
    const q = m.queues;
    const tiles = [
      ["SQS connection", m.sqs_reachable ? "✅ OK" : "❌ Down", m.sqs_error],
      ["Main queue · waiting", q ? q.main.waiting : "–", q?.main.queue],
      ["Main queue · in flight", q ? q.main.in_flight : "–", "being processed"],
      ["Dead-letter queue", q ? q.dlq.waiting : "–", q?.dlq.queue],
      ["Outbox sent / pending / failed", `${m.outbox.SENT} / ${m.outbox.PENDING} / ${m.outbox.FAILED}`, "transactional outbox"],
    ];
    $("#queueStats").innerHTML = tiles.map(([label, num, sub]) =>
      `<div class="card stat"><div class="label">${label}</div><div class="num">${num}</div><div class="muted small">${esc(sub || "")}</div></div>`).join("");
    $("#eventsBody").innerHTML = m.latest_events.map((e) => `<tr>
      <td>${e.id}</td><td>${e.event_type}</td><td>#${e.payload.order_id}${e.payload.new_status ? " → " + e.payload.new_status : ""}</td>
      <td><span class="badge ${e.status}">${e.status}</span></td><td>${e.attempts}</td>
      <td class="mono">${esc(e.sqs_message_id || e.last_error)}</td><td>${time(e.created_at)}</td></tr>`).join("")
      || `<tr><td colspan="7" class="empty">No events yet.</td></tr>`;
  } catch (err) { toast(err.message, "error"); }
}

// ------------------------------------------------------------------ boot
function start() {
  renderUser();
  switchTab(state.tab === "messaging" ? "messaging" : state.tab);
}

setInterval(() => {
  if (document.hidden) return;
  loadNotifications(true);
  if (state.tab === "orders") loadMyOrders();
  if (state.tab === "admin") loadAllOrders();
  if (state.tab === "messaging") loadMessaging();
}, 3000);

state.customer = store.get();
if (state.customer) {
  api(`/customers/${state.customer.id}/`)
    .then((c) => { state.customer = c; store.set(c); start(); })
    .catch(() => { store.set(null); state.customer = null; showLogin(); });
} else {
  showLogin();
}
