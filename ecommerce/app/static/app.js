const state = {
  customers: [],
  activeCustomerId: null,
  categories: [],
  selectedCategory: "",
  searchQuery: "",
  sort: "featured",
  inStockOnly: false,
  page: 1,
  pageSize: 20,
  cart: null,
};

const $ = (id) => document.getElementById(id);

function formatMoney(cents) {
  return `$${(Number(cents || 0) / 100).toFixed(2)}`;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(message, isError = false) {
  const el = $("toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function getActiveCustomer() {
  return state.customers.find((c) => c.id === state.activeCustomerId) || null;
}

async function loadCustomers() {
  state.customers = await apiFetch("/api/users?limit=50");
  const select = $("customerSelect");
  if (!state.customers.length) {
    select.innerHTML = `<option value="">No users seeded</option>`;
    return;
  }
  state.activeCustomerId = state.customers[0].id;
  select.innerHTML = state.customers
    .map(
      (c) =>
        `<option value="${c.id}">${escapeHtml(c.full_name)} (${escapeHtml(c.tier.toUpperCase())})</option>`
    )
    .join("");
  syncCustomerShippingAddress();
  await loadCart();
}

function syncCustomerShippingAddress() {
  const customer = getActiveCustomer();
  if (customer && customer.default_shipping_address) {
    $("shippingAddressInput").value = customer.default_shipping_address;
  }
}

async function loadCategories() {
  state.categories = await apiFetch("/api/products/categories");
  renderCategoryPills();
}

function renderCategoryPills() {
  const container = $("categoryPills");
  const pills = [
    `<button class="pill ${state.selectedCategory === "" ? "active" : ""}" data-cat="">All</button>`,
    ...state.categories.slice(0, 14).map(
      (c) =>
        `<button class="pill ${state.selectedCategory === c.category ? "active" : ""}" data-cat="${escapeHtml(
          c.category
        )}">${escapeHtml(c.category.replace(/-/g, " "))} (${c.count})</button>`
    ),
  ];
  container.innerHTML = pills.join("");
  container.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedCategory = btn.dataset.cat || "";
      state.page = 1;
      renderCategoryPills();
      loadProducts();
    });
  });
}

async function loadProducts() {
  const params = new URLSearchParams({
    page: String(state.page),
    page_size: String(state.pageSize),
    sort: state.sort,
  });
  if (state.searchQuery) params.set("q", state.searchQuery);
  if (state.selectedCategory) params.set("category", state.selectedCategory);
  if (state.inStockOnly) params.set("in_stock_only", "true");

  const data = await apiFetch(`/api/products?${params.toString()}`);
  $("resultsSummary").textContent = `Showing ${data.items.length} of ${data.total} products (Page ${data.page} of ${data.total_pages})`;
  renderProducts(data.items);
  renderPagination(data.page, data.total_pages);
}

function renderProducts(items) {
  const grid = $("productGrid");
  if (!items.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column: 1 / -1;">No products matched your filters. Try clearing your search or category filter.</div>`;
    return;
  }

  grid.innerHTML = items
    .map((p) => {
      const stockClass = p.stock === 0 ? "out" : p.stock <= 5 ? "low" : "";
      const stockText = p.stock === 0 ? "Out of stock" : p.stock <= 5 ? `Only ${p.stock} left` : `${p.stock} in stock`;
      const imgSrc = p.thumbnail_url || "";
      return `
        <article class="product-card">
          <div class="product-thumb" data-open-product="${p.id}">
            ${imgSrc ? `<img src="${escapeHtml(imgSrc)}" alt="${escapeHtml(p.title)}" loading="lazy" />` : `<span class="muted">No image</span>`}
            <span class="stock-tag ${stockClass}">${stockText}</span>
          </div>
          <div class="product-body">
            <div class="product-cat">${escapeHtml(p.category.replace(/-/g, " "))}${p.brand ? ` · ${escapeHtml(p.brand)}` : ""}</div>
            <h3 class="product-title" data-open-product="${p.id}">${escapeHtml(p.title)}</h3>
            <div class="product-meta">
              <span class="price">${formatMoney(p.price_cents)}</span>
              <span class="rating">★ ${Number(p.average_rating).toFixed(1)} (${p.review_count})</span>
            </div>
            <div class="product-actions">
              <button class="btn btn-ghost btn-sm" style="flex:1" data-open-product="${p.id}">Details</button>
              <button class="btn btn-primary btn-sm" style="flex:1" data-add-cart="${p.id}" ${p.stock === 0 ? "disabled" : ""}>Add to Cart</button>
            </div>
          </div>
        </article>
      `;
    })
    .join("");

  grid.querySelectorAll("[data-open-product]").forEach((el) => {
    el.addEventListener("click", () => openProductModal(Number(el.dataset.openProduct)));
  });
  grid.querySelectorAll("[data-add-cart]").forEach((btn) => {
    btn.addEventListener("click", () => addToCart(Number(btn.dataset.addCart), 1));
  });
}

function renderPagination(page, totalPages) {
  const nav = $("pagination");
  if (totalPages <= 1) {
    nav.innerHTML = "";
    return;
  }
  nav.innerHTML = `
    <button class="btn btn-ghost btn-sm" id="prevPageBtn" ${page <= 1 ? "disabled" : ""}>Previous</button>
    <span class="muted">Page ${page} of ${totalPages}</span>
    <button class="btn btn-ghost btn-sm" id="nextPageBtn" ${page >= totalPages ? "disabled" : ""}>Next</button>
  `;
  $("prevPageBtn")?.addEventListener("click", () => {
    state.page -= 1;
    loadProducts();
  });
  $("nextPageBtn")?.addEventListener("click", () => {
    state.page += 1;
    loadProducts();
  });
}

async function loadCart() {
  if (!state.activeCustomerId) return;
  state.cart = await apiFetch(`/api/carts/${state.activeCustomerId}`);
  $("cartBadge").textContent = String(state.cart.item_count);
  renderCart();
}

function renderCart() {
  const body = $("cartItems");
  const totals = $("cartTotals");
  const cart = state.cart;

  if (!cart || !cart.items.length) {
    body.innerHTML = `<div class="empty-state">Your cart is empty. Add items from the catalog to test checkout.</div>`;
    totals.innerHTML = "";
    $("checkoutSubmitBtn").disabled = true;
    return;
  }

  $("checkoutSubmitBtn").disabled = false;
  body.innerHTML = cart.items
    .map(
      (item) => `
      <div class="cart-item">
        ${item.thumbnail_url ? `<img src="${escapeHtml(item.thumbnail_url)}" alt="${escapeHtml(item.product_title)}" />` : ""}
        <div class="cart-item-info">
          <div style="font-weight:600; font-size:14px;">${escapeHtml(item.product_title)}</div>
          <div class="muted">${formatMoney(item.unit_price_cents)} each · SKU ${escapeHtml(item.product_sku)}</div>
          <div class="qty-controls">
            <button data-qty-id="${item.id}" data-qty="${item.quantity - 1}">−</button>
            <span>${item.quantity}</span>
            <button data-qty-id="${item.id}" data-qty="${item.quantity + 1}">+</button>
            <strong style="margin-left:auto;">${formatMoney(item.line_total_cents)}</strong>
          </div>
        </div>
      </div>
    `
    )
    .join("");

  body.querySelectorAll("[data-qty-id]").forEach((btn) => {
    btn.addEventListener("click", () =>
      updateCartItem(Number(btn.dataset.qtyId), Number(btn.dataset.qty))
    );
  });

  const estTotal = cart.subtotal_cents + cart.estimated_shipping_cents;
  totals.innerHTML = `
    <div class="row"><span>Subtotal (${cart.item_count} items)</span><span>${formatMoney(cart.subtotal_cents)}</span></div>
    <div class="row"><span>Estimated Shipping</span><span>${cart.estimated_shipping_cents === 0 ? "FREE" : formatMoney(cart.estimated_shipping_cents)}</span></div>
    <div class="row total-row"><span>Estimated Total</span><span>${formatMoney(estTotal)}</span></div>
  `;
}

async function addToCart(productId, quantity = 1) {
  if (!state.activeCustomerId) {
    showToast("No customer account available", true);
    return;
  }
  try {
    state.cart = await apiFetch(`/api/carts/${state.activeCustomerId}/items`, {
      method: "POST",
      body: JSON.stringify({ product_id: productId, quantity }),
    });
    $("cartBadge").textContent = String(state.cart.item_count);
    renderCart();
    showToast("Added to cart");
  } catch (err) {
    showToast(err.message, true);
  }
}

async function updateCartItem(itemId, quantity) {
  try {
    state.cart = await apiFetch(`/api/carts/${state.activeCustomerId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify({ quantity }),
    });
    $("cartBadge").textContent = String(state.cart.item_count);
    renderCart();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function handleCheckout(e) {
  e.preventDefault();
  if (!state.activeCustomerId) return;
  try {
    const order = await apiFetch("/api/orders/checkout", {
      method: "POST",
      body: JSON.stringify({
        customer_id: state.activeCustomerId,
        shipping_address: $("shippingAddressInput").value.trim(),
        coupon_code: $("couponInput").value.trim() || null,
        payment_method: $("paymentMethodSelect").value,
        simulate_payment_failure: $("simulateFailCheck").checked,
      }),
    });
    await Promise.all([loadCart(), loadProducts()]);
    closeCart();
    if (order.payment?.status === "failed") {
      showToast(`Order ${order.order_number} payment failed (simulated). Cart preserved.`, true);
    } else {
      showToast(`Order ${order.order_number} placed! Total: ${formatMoney(order.total_cents)}`);
    }
    openOrdersModal();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function openProductModal(productId) {
  const product = await apiFetch(`/api/products/${productId}`);
  $("productModalTitle").textContent = product.title;
  const imgUrl = (product.images && product.images[0]) || product.thumbnail_url || "";
  const reviewsHtml = product.reviews.length
    ? product.reviews
        .map(
          (r) => `
        <div class="review-card">
          <div style="display:flex; justify-content:space-between;">
            <strong>${escapeHtml(r.reviewer_name)}</strong>
            <span class="rating">${"★".repeat(r.rating)}${"☆".repeat(5 - r.rating)}</span>
          </div>
          <p style="margin:6px 0 0; font-size:14px;">${escapeHtml(r.comment)}</p>
        </div>`
        )
        .join("")
    : `<p class="muted">No reviews yet.</p>`;

  $("productModalBody").innerHTML = `
    <div class="detail-grid">
      <div>
        ${imgUrl ? `<img class="detail-img" src="${escapeHtml(imgUrl)}" alt="${escapeHtml(product.title)}" />` : ""}
      </div>
      <div>
        <div class="product-cat">${escapeHtml(product.category)} · SKU ${escapeHtml(product.sku)}</div>
        <div style="font-size:24px; font-weight:700; margin:6px 0;">${formatMoney(product.price_cents)}</div>
        <p>${escapeHtml(product.description)}</p>
        <div class="meta-chips">
          <span class="chip">Rating: ★ ${Number(product.average_rating).toFixed(1)} (${product.review_count})</span>
          <span class="chip">Stock: ${product.stock}</span>
          ${product.warranty_information ? `<span class="chip">Warranty: ${escapeHtml(product.warranty_information)}</span>` : ""}
          ${product.return_policy ? `<span class="chip">Return: ${escapeHtml(product.return_policy)}</span>` : ""}
          ${product.shipping_information ? `<span class="chip">Shipping: ${escapeHtml(product.shipping_information)}</span>` : ""}
        </div>
        <button class="btn btn-primary" id="modalAddCartBtn" ${product.stock === 0 ? "disabled" : ""}>Add to Cart</button>
      </div>
    </div>
    <hr style="border:none; border-top:1px solid var(--border); margin:20px 0;" />
    <h3 style="margin-top:0;">Customer Reviews (${product.reviews.length})</h3>
    ${reviewsHtml}
  `;
  $("modalAddCartBtn")?.addEventListener("click", () => addToCart(product.id, 1));
  $("productModal").classList.remove("hidden");
}

async function openOrdersModal() {
  if (!state.activeCustomerId) return;
  const customer = getActiveCustomer();
  $("ordersModalSub").textContent = customer
    ? `${customer.full_name} · ${customer.email} · ${customer.tier.toUpperCase()} Tier`
    : "";
  const orders = await apiFetch(`/api/orders?customer_id=${state.activeCustomerId}`);

  if (!orders.length) {
    $("ordersModalBody").innerHTML = `<div class="empty-state">No orders yet for this customer.</div>`;
  } else {
    $("ordersModalBody").innerHTML = orders
      .map((o) => {
        const itemsHtml = o.items
          .map(
            (i) =>
              `<div style="display:flex; justify-content:space-between; font-size:13px; padding:3px 0;">
                <span>${escapeHtml(i.product_title)} × ${i.quantity}</span>
                <span>${formatMoney(i.line_total_cents)}</span>
              </div>`
          )
          .join("");
        const ship = o.shipment;
        const canCancel = o.status === "pending" || o.status === "processing";
        const canReturn = o.status === "delivered" || o.status === "partially_refunded";
        return `
          <div class="order-card">
            <div class="order-head">
              <div>
                <strong>${escapeHtml(o.order_number)}</strong>
                <span class="muted"> · ${new Date(o.created_at).toLocaleDateString()}</span>
              </div>
              <span class="status-pill status-${escapeHtml(o.status)}">${escapeHtml(o.status.replace(/_/g, " "))}</span>
            </div>
            ${itemsHtml}
            <div style="display:flex; justify-content:space-between; font-size:13px; margin-top:8px; padding-top:8px; border-top:1px solid var(--border);">
              <span class="muted">
                Payment: ${escapeHtml(o.payment?.method || "n/a")} (${escapeHtml(o.payment?.status || "n/a")})
                ${o.coupon_code ? ` · Coupon: ${escapeHtml(o.coupon_code)}` : ""}
              </span>
              <strong>Total: ${formatMoney(o.total_cents)}</strong>
            </div>
            ${
              ship
                ? `<div class="muted" style="margin-top:6px;">
                    Shipment: ${escapeHtml(ship.carrier)} · Tracking <code>${escapeHtml(ship.tracking_number)}</code> · ${escapeHtml(ship.status)}
                    ${ship.last_location ? ` (${escapeHtml(ship.last_location)})` : ""}
                  </div>`
                : ""
            }
            ${ship?.delay_reason ? `<div class="alert-box">Delay Notice: ${escapeHtml(ship.delay_reason)}</div>` : ""}
            ${
              o.return_requests?.length
                ? o.return_requests
                    .map(
                      (r) => `<div class="alert-box">Return ${escapeHtml(r.rma_number)} (${escapeHtml(r.status)}): ${escapeHtml(r.reason_code)} · Refund ${formatMoney(r.refund_amount_cents)}</div>`
                    )
                    .join("")
                : ""
            }
            <div style="display:flex; gap:8px; margin-top:10px;">
              ${canCancel ? `<button class="btn btn-danger btn-sm" data-cancel-order="${o.id}">Cancel Order</button>` : ""}
              ${canReturn ? `<button class="btn btn-ghost btn-sm" data-return-order="${o.id}">Request Return</button>` : ""}
            </div>
          </div>
        `;
      })
      .join("");

    $("ordersModalBody")
      .querySelectorAll("[data-cancel-order]")
      .forEach((btn) => btn.addEventListener("click", () => cancelOrder(Number(btn.dataset.cancelOrder))));
    $("ordersModalBody")
      .querySelectorAll("[data-return-order]")
      .forEach((btn) => btn.addEventListener("click", () => requestReturn(Number(btn.dataset.returnOrder))));
  }

  $("ordersModal").classList.remove("hidden");
}

async function cancelOrder(orderId) {
  try {
    await apiFetch(`/api/orders/${orderId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason: "Customer requested cancellation in storefront" }),
    });
    showToast("Order cancelled and payment refunded");
    await Promise.all([openOrdersModal(), loadProducts()]);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function requestReturn(orderId) {
  try {
    const rma = await apiFetch(`/api/orders/${orderId}/returns`, {
      method: "POST",
      body: JSON.stringify({
        reason_code: "damaged_item",
        customer_note: "Return requested via storefront UI",
      }),
    });
    showToast(`Return ${rma.rma_number} opened`);
    await openOrdersModal();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function openPoliciesModal() {
  const policies = await apiFetch("/api/policies");
  $("policiesModalBody").innerHTML = policies.length
    ? policies
        .map(
          (p) => `
          <div class="policy-card">
            <h3 style="margin:0 0 4px;">${escapeHtml(p.title)}</h3>
            <p class="muted" style="margin-bottom:8px;">${escapeHtml(p.summary)}</p>
            <p style="margin:0; font-size:14px;">${escapeHtml(p.content)}</p>
          </div>`
        )
        .join("")
    : `<div class="empty-state">No policies seeded yet.</div>`;
  $("policiesModal").classList.remove("hidden");
}

function openCart() {
  $("cartOverlay").classList.remove("hidden");
  $("cartDrawer").classList.remove("hidden");
}

function closeCart() {
  $("cartOverlay").classList.add("hidden");
  $("cartDrawer").classList.add("hidden");
}

function wireEvents() {
  $("brandHome").addEventListener("click", () => {
    state.selectedCategory = "";
    state.searchQuery = "";
    state.page = 1;
    $("searchInput").value = "";
    renderCategoryPills();
    loadProducts();
  });

  $("searchBtn").addEventListener("click", () => {
    state.searchQuery = $("searchInput").value.trim();
    state.page = 1;
    loadProducts();
  });
  $("searchInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      state.searchQuery = $("searchInput").value.trim();
      state.page = 1;
      loadProducts();
    }
  });
  $("sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    state.page = 1;
    loadProducts();
  });
  $("inStockToggle").addEventListener("change", (e) => {
    state.inStockOnly = e.target.checked;
    state.page = 1;
    loadProducts();
  });
  $("customerSelect").addEventListener("change", async (e) => {
    state.activeCustomerId = Number(e.target.value);
    syncCustomerShippingAddress();
    await loadCart();
  });

  $("cartBtn").addEventListener("click", openCart);
  $("closeCartBtn").addEventListener("click", closeCart);
  $("cartOverlay").addEventListener("click", closeCart);
  $("checkoutForm").addEventListener("submit", handleCheckout);
  $("ordersBtn").addEventListener("click", openOrdersModal);
  $("policiesBtn").addEventListener("click", openPoliciesModal);

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $(btn.dataset.closeModal).classList.add("hidden");
    });
  });
  document.querySelectorAll(".modal").forEach((modal) => {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.add("hidden");
    });
  });
}

async function init() {
  wireEvents();
  try {
    await Promise.all([loadCustomers(), loadCategories(), loadProducts()]);
  } catch (err) {
    showToast(`Failed to initialize storefront: ${err.message}`, true);
  }
}

init();
