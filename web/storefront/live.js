(function () {
  "use strict";

  var LIVE = {
    products: {},
    loaded: false,
    error: false,
    order: { inFlight: false, key: null, signature: null }
  };
  var INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

  var $ = function (selector, scope) { return (scope || document).querySelector(selector); };
  var $$ = function (selector, scope) { return Array.prototype.slice.call((scope || document).querySelectorAll(selector)); };

  function money(paise) {
    var value = Number(paise);
    if (!isFinite(value)) value = 0;
    return INR.format(value / 100);
  }

  function setNote(text) {
    var note = $("#cart-note");
    if (note) note.textContent = text;
  }

  function readCart() {
    try {
      var raw = window.localStorage.getItem("vastra.cart");
      var lines = raw ? JSON.parse(raw) : [];
      return Array.isArray(lines) ? lines : [];
    } catch (error) {
      return [];
    }
  }

  function makeKey() {
    return "web-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
  }

  function stockLabel(product) {
    if (product.stock <= 0) return "Sold out";
    if (product.stock <= (product.low_stock || 0)) return "Only " + product.stock + " left";
    return "In stock: " + product.stock;
  }

  function loadStock() {
    return fetch("/api/products", { headers: { "Accept": "application/json" }, cache: "no-store" }).then(function (response) {
      if (!response.ok) throw new Error("Stock request failed (" + response.status + ")");
      return response.json();
    }).then(function (data) {
      var list = (data && data.products) || [];
      var catalog = Array.isArray(window.VASTRA_PRODUCTS) ? window.VASTRA_PRODUCTS : [];
      var byId = {};
      list.forEach(function (item) { byId[item.id] = item; });
      LIVE.products = byId;
      LIVE.loaded = true;
      LIVE.error = false;
      catalog.forEach(function (product) {
        var live = byId[product.id];
        if (!live) return;
        product.stock = live.stock;
        product.lowStock = live.low_stock;
        product.price_paise = live.price_paise;
      });
      decorateGrid();
    }).catch(function () {
      LIVE.error = true;
      setNote("Live stock is unavailable right now — orders may fail until it returns.");
    });
  }

  function decorateGrid() {
    if (!LIVE.loaded) return;
    $$(".product-card").forEach(function (card) {
      var viewButton = $("[data-view]", card);
      if (!viewButton) return;
      var product = LIVE.products[viewButton.getAttribute("data-view")];
      if (!product) return;
      card.classList.toggle("is-sold-out", product.stock <= 0);
      var line = $(".live-stock", card);
      if (!line) {
        line = document.createElement("p");
        line.className = "live-stock";
        var actions = $(".card-actions", card);
        if (actions && actions.parentNode) actions.parentNode.insertBefore(line, actions);
        else card.appendChild(line);
      }
      line.textContent = stockLabel(product);
      line.classList.toggle("is-low", product.stock > 0 && product.stock <= (product.low_stock || 0));
      line.classList.toggle("is-out", product.stock <= 0);
      $$("[data-add]", card).forEach(function (button) {
        var out = product.stock <= 0;
        button.disabled = out;
        button.textContent = out ? "Sold out" : "Add to bag";
      });
    });
  }

  function decorateQuick(id) {
    if (!LIVE.loaded || !id) return;
    var product = LIVE.products[id];
    var detail = $("#product-detail");
    if (!product || !detail) return;
    var info = $(".quick-info", detail);
    if (!info) return;
    var previous = $(".quick-stock", detail);
    if (previous && previous.parentNode) previous.parentNode.removeChild(previous);
    var line = document.createElement("p");
    line.className = "quick-stock" + (product.stock <= 0 ? " is-out" : (product.stock <= (product.low_stock || 0) ? " is-low" : ""));
    line.textContent = product.stock <= 0 ? "Sold out online — check back for a restock." : stockLabel(product);
    var addButton = $("#add-to-bag", detail);
    if (addButton && addButton.parentNode) addButton.parentNode.insertBefore(line, addButton);
    if (addButton && product.stock <= 0) {
      addButton.disabled = true;
      addButton.textContent = "Sold out";
    }
  }

  // The list is redrawn after every removal, so take the first button each time.
  function emptyBag() {
    for (var guard = 0; guard < 200; guard += 1) {
      var removeButton = $("#cart-items [data-remove]");
      if (!removeButton) return;
      removeButton.click();
    }
  }

  function wireAdminLink() {
    var link = $("#owner-dashboard-link");
    if (!link) return;
    link.setAttribute("href", "/admin/");
    link.hidden = false;
  }

  function cartSignature(lines) {
    return lines.map(function (line) {
      return line.id + ":" + (line.size || "") + ":" + (line.color || "") + ":" + line.qty;
    }).sort().join("|");
  }

  function currentKey(signature) {
    if (!LIVE.order.key || LIVE.order.signature !== signature) {
      LIVE.order.key = makeKey();
      LIVE.order.signature = signature;
    }
    return LIVE.order.key;
  }

  function setCheckoutBusy(busy) {
    var button = $("#cart-checkout");
    if (!button) return;
    button.disabled = Boolean(busy);
    if (busy) {
      button.setAttribute("aria-busy", "true");
      button.textContent = "Placing order…";
    } else {
      button.removeAttribute("aria-busy");
      button.textContent = "Checkout";
    }
  }

  function handleCheckout() {
    if (LIVE.order.inFlight) return;
    var lines = readCart().filter(function (line) { return line && line.id && line.qty > 0; });
    if (!lines.length) { setNote("Your bag is empty — add something first."); return; }
    var signature = cartSignature(lines);
    var key = currentKey(signature);
    LIVE.order.inFlight = true;
    setCheckoutBusy(true);
    setNote("Placing your order…");
    fetch("/api/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify({
        items: lines.map(function (line) { return { product_id: line.id, size: line.size || "", color: line.color || "", qty: line.qty }; }),
        idempotency_key: key
      })
    }).then(function (response) {
      return response.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (error) { data = null; }
        if (response.ok && data && data.invoice) return data;
        var message = data && data.error ? data.error.message : "Checkout failed (" + response.status + ").";
        var failure = new Error(message);
        failure.status = response.status;
        throw failure;
      });
    }).then(function (data) {
      var invoice = data.invoice;
      LIVE.order.inFlight = false;
      LIVE.order.key = null;
      LIVE.order.signature = null;
      setCheckoutBusy(false);
      emptyBag();
      setNote("Demo order " + invoice.number + " recorded — " + money(invoice.total_paise) + ". No payment taken, nothing will ship.");
      loadStock();
    }).catch(function (error) {
      LIVE.order.inFlight = false;
      setCheckoutBusy(false);
      if (error.status === 409 || error.status === 422) {
        setNote(error.message + " Your bag is unchanged — adjust quantities and try again.");
        loadStock();
      } else {
        setNote("We could not confirm the order (" + (error.message || "network error") + "). Please press Checkout again — retrying is safe and will not create a duplicate order.");
      }
    });
  }


  function initLive() {
    wireAdminLink();
    var oldButton = $("#cart-checkout");
    if (oldButton && oldButton.parentNode) {
      var freshButton = oldButton.cloneNode(true);
      oldButton.parentNode.replaceChild(freshButton, oldButton);
      freshButton.addEventListener("click", handleCheckout);
    }
    document.addEventListener("click", function (event) {
      var target = event.target;
      if (!(target instanceof Element)) return;
      if (target.closest(".filter-chip")) {
        window.setTimeout(decorateGrid, 0);
        return;
      }
      var viewButton = target.closest("[data-view]");
      var productButton = target.closest(".ring-card[data-product], .shot-button[data-product]");
      if (viewButton) decorateQuick(viewButton.getAttribute("data-view"));
      else if (productButton) decorateQuick(productButton.getAttribute("data-product"));
    });
    loadStock();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initLive);
  } else {
    initLive();
  }
})();
