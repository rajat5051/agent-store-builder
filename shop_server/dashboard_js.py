"""Owner dashboard JavaScript for the store.

The stage-2/3 build renders every table row with DOM builders and textContent;
the stage-1 build plugs in a first-pass string-templated invoice row that
concatenates customer text into innerHTML, which the Verifier's xss_safe check
and the owner review reject. No external libraries: one fetch wrapper, state,
and small render functions.
"""

from __future__ import annotations

import json

from shop_pages.catalog import STORE_NAME

JS_TEMPLATE = r"""(function () {
  "use strict";

  var TOKEN_KEY = "vastra.owner.token";
  var INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 0, maximumFractionDigits: 2 });
  var DATE_FMT = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  var TIME_FMT = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  var DAY_FMT = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", timeZone: "UTC" });

  var state = {
    token: null,
    activeTab: "overview",
    overview: null,
    products: [],
    invoices: [],
    stockTarget: null,
    editTarget: null,
    viewInvoice: null,
    looks: null
  };

  var $ = function (selector, scope) { return (scope || document).querySelector(selector); };
  var $$ = function (selector, scope) { return Array.prototype.slice.call((scope || document).querySelectorAll(selector)); };

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    var spec = attrs || {};
    Object.keys(spec).forEach(function (key) {
      var value = spec[key];
      if (value === null || value === undefined || value === false) return;
      if (key === "text") { node.textContent = String(value); return; }
      if (key === "class") { node.className = String(value); return; }
      if (key === "value") { node.value = String(value); return; }
      if (key === "checked") { node.checked = Boolean(value); return; }
      if (key === "disabled") { node.disabled = Boolean(value); return; }
      if (key === "style") { node.setAttribute("style", String(value)); return; }
      node.setAttribute(key, value === true ? "" : String(value));
    });
    addChildren(node, children);
    return node;
  }

  function addChildren(node, children) {
    if (children === null || children === undefined || children === false) return;
    if (Array.isArray(children)) {
      children.forEach(function (child) { addChildren(node, child); });
      return;
    }
    if (typeof children === "string" || typeof children === "number") {
      node.appendChild(document.createTextNode(String(children)));
      return;
    }
    node.appendChild(children);
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function setText(id, value) {
    var node = document.getElementById(id);
    if (node) node.textContent = value;
  }

  function setStatus(id, message, isError) {
    var node = document.getElementById(id);
    if (!node) return;
    node.textContent = message || "";
    node.classList.toggle("is-error", Boolean(isError));
  }

  function setBusy(button, flag) {
    if (!button) return;
    button.disabled = Boolean(flag);
    if (flag) button.setAttribute("aria-busy", "true");
    else button.removeAttribute("aria-busy");
  }

  function money(paise) {
    var value = Number(paise);
    if (!isFinite(value)) value = 0;
    return INR.format(value / 100);
  }

  function rupeesToPaise(raw) {
    var text = String(raw === null || raw === undefined ? "" : raw).trim();
    if (!text) return null;
    var value = Number(text);
    if (!isFinite(value) || value < 0) return null;
    return Math.round(value * 100);
  }

  function wholeNumber(raw, minimum) {
    var text = String(raw === null || raw === undefined ? "" : raw).trim();
    if (!text) return null;
    var value = Number(text);
    if (!isFinite(value) || Math.floor(value) !== value || value < minimum) return null;
    return value;
  }

  function parseDate(iso) {
    var date = new Date(iso);
    return isNaN(date.getTime()) ? null : date;
  }

  function shortDate(iso) {
    var date = parseDate(iso);
    return date ? DATE_FMT.format(date) : "—";
  }

  function dateTime(iso) {
    var date = parseDate(iso);
    return date ? TIME_FMT.format(date) : "—";
  }

  function shortDay(day) {
    var date = new Date(day + "T00:00:00Z");
    return isNaN(date.getTime()) ? day : DAY_FMT.format(date);
  }

  function api(method, path, body, options) {
    var opts = options || {};
    var headers = { "Accept": "application/json" };
    var raw = body instanceof Blob;
    if (body !== undefined) headers["Content-Type"] = raw ? body.type : "application/json";
    if (state.token && !opts.anonymous) headers["Authorization"] = "Bearer " + state.token;
    return fetch(path, {
      method: method,
      headers: headers,
      body: body === undefined ? undefined : (raw ? body : JSON.stringify(body)),
      cache: "no-store"
    }).then(function (response) {
      return response.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (error) { data = null; }
        if (response.ok) return data || {};
        var info = data && data.error ? data.error : { code: "http_" + response.status, message: "Request failed (" + response.status + ")." };
        var failure = new Error(info.message || "Request failed.");
        failure.code = info.code || "error";
        failure.status = response.status;
        failure.details = info.details || null;
        throw failure;
      });
    });
  }

  // -- photos and colours ---------------------------------------------------

  var MAX_COLORS = 8;
  var PHOTO_WIDTH = 1200;

  function photoUrl(path) { return "/" + path; }

  function fullHex(hex) {
    var value = String(hex || "").toLowerCase();
    if (/^#[0-9a-f]{3}$/.test(value)) return "#" + value[1] + value[1] + value[2] + value[2] + value[3] + value[3];
    return /^#[0-9a-f]{6}/.test(value) ? value.slice(0, 7) : "#cccccc";
  }

  // Shrinks the photo in the browser. This also removes hidden data such as GPS location.
  function shrinkPhoto(file) {
    return new Promise(function (resolve, reject) {
      if (!file) { reject(new Error("Choose a photo.")); return; }
      if (file.size > 25000000) { reject(new Error("That photo is larger than 25 MB.")); return; }
      var unreadable = function () { reject(new Error("This file could not be opened as a photo. Use a JPG, PNG or WebP file.")); };
      var reader = new FileReader();
      reader.onerror = unreadable;
      reader.onload = function () {
        var image = new Image();
        image.onerror = unreadable;
        image.onload = function () {
          var scale = Math.min(1, PHOTO_WIDTH / Math.max(image.naturalWidth, image.naturalHeight, 1));
          var canvas = document.createElement("canvas");
          canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
          canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
          var paint = canvas.getContext("2d");
          paint.fillStyle = "#ffffff";
          paint.fillRect(0, 0, canvas.width, canvas.height);
          paint.drawImage(image, 0, 0, canvas.width, canvas.height);
          canvas.toBlob(function (blob) { if (blob) resolve(blob); else unreadable(); }, "image/jpeg", 0.86);
        };
        image.src = reader.result;
      };
      reader.readAsDataURL(file);
    });
  }

  function uploadPhoto(file) {
    return shrinkPhoto(file).then(function (blob) {
      return api("POST", "/api/admin/images", blob);
    }).then(function (data) { return data.image; });
  }

  // looks = { box, status, image, colors: [{ name, hex, image }], pending }
  function openLooks(boxId, statusId, image, colors) {
    state.looks = {
      box: document.getElementById(boxId), status: statusId, image: image || "", pending: 0,
      colors: (colors || []).map(function (color) { return { name: color.name, hex: fullHex(color.hex), image: color.image || "" }; })
    };
    drawLooks();
  }

  function photoButton(label, looks, done) {
    var input = el("input", { type: "file", accept: "image/jpeg,image/png,image/webp", class: "file-input", "aria-label": label });
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) return;
      looks.pending += 1;
      setStatus(looks.status, "Uploading photo…", false);
      uploadPhoto(file).then(function (path) {
        looks.pending -= 1;
        done(path);
        if (state.looks !== looks) return;
        setStatus(looks.status, "Photo ready. Save to put it in the shop.", false);
        drawLooks();
      }).catch(function (error) {
        looks.pending -= 1;
        input.value = "";
        if (!handleAuthFailure(error)) setStatus(looks.status, error.message || "Could not upload the photo.", true);
      });
    });
    return el("label", { class: "button button-ghost button-small file-button" }, [label.indexOf("Change") === 0 ? "Change photo" : "Upload photo", input]);
  }

  function thumb(path, className) {
    return path
      ? el("img", { class: className, src: photoUrl(path), alt: "", width: "56", height: "70" })
      : el("span", { class: className + " thumb-empty", "aria-hidden": "true" });
  }

  function drawLooks() {
    var looks = state.looks;
    if (!looks || !looks.box) return;
    clear(looks.box);
    var uploaded = looks.image.indexOf("media/") === 0;
    addChildren(looks.box, [
      el("span", { class: "field-label", text: "Product photo" }),
      el("div", { class: "look-row" }, [
        thumb(looks.image, "thumb"),
        photoButton(uploaded ? "Change product photo" : "Upload product photo", looks, function (path) {
          looks.image = path;
          // Drawings would hide the new photo, so colours without their own photo now show it.
          looks.colors.forEach(function (color) { if (color.image.indexOf("media/") !== 0) color.image = ""; });
        })
      ]),
      el("span", { class: "field-label", text: "Colours buyers can choose" }),
      el("p", { class: "muted look-hint", text: "A colour without its own photo shows the product photo." })
    ]);
    looks.colors.forEach(function (color, index) {
      var spoken = color.name || "colour " + (index + 1);
      var name = el("input", { type: "text", maxlength: "32", value: color.name, placeholder: "Colour name", "aria-label": "Name of " + spoken });
      var hex = el("input", { type: "color", value: color.hex, "aria-label": "Shade of " + spoken });
      name.addEventListener("input", function () { color.name = name.value; });
      hex.addEventListener("input", function () { color.hex = hex.value; });
      var own = color.image.indexOf("media/") === 0;
      var remove = el("button", { class: "icon-button", type: "button", "aria-label": "Remove " + spoken, text: "×" });
      remove.addEventListener("click", function () {
        if (looks.colors.length < 2) { setStatus(looks.status, "A product needs at least one colour.", true); return; }
        looks.colors.splice(index, 1);
        drawLooks();
      });
      looks.box.appendChild(el("div", { class: "look-row look-color" }, [
        thumb(color.image || looks.image, "thumb thumb-small"), hex, name,
        photoButton((own ? "Change photo for " : "Upload photo for ") + spoken, looks, function (path) { color.image = path; }), remove
      ]));
    });
    if (looks.colors.length < MAX_COLORS) {
      var add = el("button", { class: "button button-ghost button-small look-add", type: "button", text: "Add a colour" });
      add.addEventListener("click", function () {
        looks.colors.push({ name: "", hex: "#8a8a8a", image: "" });
        drawLooks();
        var names = $$(".look-color input[type=text]", looks.box);
        if (names.length) names[names.length - 1].focus();
      });
      looks.box.appendChild(add);
    }
  }

  // Returns the payload fields, or null after showing what needs fixing.
  function readLooks() {
    var looks = state.looks;
    var problem = "";
    var seen = {};
    if (looks.pending > 0) problem = "Wait for the photo to finish uploading.";
    var colors = looks.colors.map(function (color) {
      var name = color.name.trim();
      if (!name) problem = problem || "Give every colour a name.";
      if (/[<>"]/.test(name)) problem = problem || "Colour names cannot contain < > or double quotes.";
      if (seen[name.toLowerCase()]) problem = problem || "The colour " + name + " is listed twice.";
      seen[name.toLowerCase()] = true;
      var out = { name: name, hex: color.hex };
      if (color.image) out.image = color.image;
      return out;
    });
    if (problem) { setStatus(looks.status, problem, true); return null; }
    var fields = { colors: colors };
    if (looks.image) fields.image = looks.image;
    return fields;
  }

  function clearToken() {
    state.token = null;
    try { window.sessionStorage.removeItem(TOKEN_KEY); } catch (error) { /* storage blocked */ }
  }

  function handleAuthFailure(error) {
    if (error && error.status === 401) {
      clearToken();
      showLogin("Your session expired. Sign in again.");
      return true;
    }
    return false;
  }

  // -- views ---------------------------------------------------------------

  function showLogin(message) {
    $("#login-view").hidden = false;
    $("#app-view").hidden = true;
    state.overview = null;
    state.products = [];
    state.invoices = [];
    setStatus("login-status", message || "", Boolean(message));
    var title = $("#login-title");
    if (title && message) {
      title.focus();
    }
  }

  function showApp() {
    $("#login-view").hidden = true;
    $("#app-view").hidden = false;
    showTab(state.activeTab);
  }

  function showTab(name) {
    state.activeTab = name;
    ["overview", "stock", "invoices"].forEach(function (tab) {
      var panel = document.getElementById("tab-" + tab);
      if (panel) panel.hidden = tab !== name;
    });
    $$(".tab-button").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.getAttribute("data-tab") === name));
    });
  }

  function refreshAll(announce) {
    return Promise.all([loadOverview(), loadProducts(), loadInvoices()]).then(function () {
      if (announce) {
        var now = new Date();
        setStatus("app-status", "Refreshed at " + now.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) + ".", false);
      }
    }).catch(function (error) {
      if (!handleAuthFailure(error)) setStatus("app-status", "Could not refresh: " + (error.message || "request failed"), true);
    });
  }

  // -- overview ------------------------------------------------------------

  function loadOverview() {
    return api("GET", "/api/admin/overview").then(function (data) {
      state.overview = data.overview;
      renderOverview();
    });
  }

  function renderOverview() {
    var overview = state.overview;
    if (!overview) return;
    setText("stat-total-sales", money(overview.total_sales_paise));
    setText("stat-paid-invoices", String(overview.paid_invoices));
    setText("stat-units-sold", String(overview.units_sold));
    setText("stat-avg-order", money(overview.average_order_paise));
    setText("stat-inventory-value", money(overview.inventory_value_paise));
    setText("stat-low-stock", String(overview.low_stock_count));
    renderChart(overview.sales_last_7_days || []);
    renderLowStock(overview.low_stock || []);
    renderTopSellers(overview.top_sellers || []);
    renderMovements(overview.recent_movements || []);
    renderRecentInvoices(overview.recent_invoices || []);
  }

  function renderChart(days) {
    var chart = $("#sales-chart");
    if (!chart) return;
    clear(chart);
    var max = 0;
    days.forEach(function (day) { if (day.total_paise > max) max = day.total_paise; });
    var summary = "Daily paid sales for the last " + days.length + " days.";
    if (!days.length) {
      chart.appendChild(el("p", { class: "empty", text: "No sales data yet." }));
      return;
    }
    days.forEach(function (day) {
      var pct = max > 0 && day.total_paise > 0 ? Math.max(2, Math.round((day.total_paise / max) * 100)) : 0;
      chart.appendChild(el("div", { class: "bar-col" }, [
        el("span", { class: "bar-value", text: day.total_paise > 0 ? money(day.total_paise) : "—" }),
        el("div", { class: "bar-track" }, [el("div", { class: "bar-fill", style: "height:" + pct + "%" })]),
        el("span", { class: "bar-label", text: shortDay(day.date) })
      ]));
    });
    chart.setAttribute("aria-label", summary + " Today is " + money(days[days.length - 1].total_paise) + ".");
  }

  function renderLowStock(rows) {
    var root = $("#low-stock-list");
    if (!root) return;
    clear(root);
    if (!rows.length) {
      root.appendChild(el("p", { class: "empty", text: "Every product is above its low-stock alert level." }));
      return;
    }
    root.appendChild(el("ul", { class: "list" }, rows.map(function (row) {
      return el("li", {}, [
        el("span", { class: "strong", text: row.name }),
        el("span", { class: "stock-low", text: row.stock + " left · alert at " + row.low_stock })
      ]);
    })));
  }

  function renderTopSellers(rows) {
    var root = $("#top-sellers-list");
    if (!root) return;
    clear(root);
    if (!rows.length) {
      root.appendChild(el("p", { class: "empty", text: "No paid sales yet — top sellers will appear here." }));
      return;
    }
    root.appendChild(el("ul", { class: "list" }, rows.map(function (row) {
      return el("li", {}, [
        el("span", { class: "strong", text: row.name }),
        el("span", { class: "note", text: row.units + " sold · " + money(row.revenue_paise) })
      ]);
    })));
  }

  function renderMovements(rows) {
    var root = $("#movement-list");
    if (!root) return;
    clear(root);
    if (!rows.length) {
      root.appendChild(el("p", { class: "empty", text: "No stock movements yet." }));
      return;
    }
    root.appendChild(el("ul", { class: "list" }, rows.map(function (row) {
      var sign = row.delta > 0 ? "+" : "";
      return el("li", {}, [
        el("span", { class: "strong", text: row.product_name || row.product_id }),
        el("span", { class: "note", text: sign + row.delta + " · " + row.reason + " · balance " + row.balance_after })
      ]);
    })));
  }

  function renderRecentInvoices(rows) {
    var root = $("#recent-invoices");
    if (!root) return;
    clear(root);
    if (!rows.length) {
      root.appendChild(el("p", { class: "empty", text: "No invoices yet. Online orders and manual invoices will appear here." }));
      return;
    }
    root.appendChild(el("ul", { class: "list" }, rows.map(function (invoice) {
      var label = invoice.number + " · " + (invoice.customer_name || "Guest") + " · " + money(invoice.total_paise) + " · " + (invoice.status === "void" ? "Void" : "Paid");
      return el("li", {}, [
        el("button", { class: "button button-ghost button-small", type: "button", "data-open-invoice": invoice.id, "aria-label": "Open invoice " + invoice.number, text: label }),
        el("span", { class: "note", text: shortDate(invoice.created_at) })
      ]);
    })));
  }

  // -- products & stock ----------------------------------------------------

  function loadProducts() {
    return api("GET", "/api/admin/products").then(function (data) {
      state.products = data.products || [];
      renderStock();
    });
  }

  function productById(id) {
    var found = null;
    state.products.forEach(function (product) { if (product.id === id) found = product; });
    return found;
  }

  function stockRow(product) {
    var low = product.stock <= product.low_stock;
    var price = money(product.price_paise) + (product.compare_at_paise ? " · was " + money(product.compare_at_paise) : "");
    return el("tr", { "data-product": product.id }, [
      el("th", { scope: "row" }, [el("span", { class: "product-cell" }, [thumb((product.colors[0] && product.colors[0].image) || product.image, "thumb thumb-small"), el("span", { text: product.name })])]),
      el("td", { text: product.category }),
      el("td", { class: "num", text: price }),
      el("td", { class: low ? "num stock-low" : "num", text: String(product.stock) }),
      el("td", { class: "num", text: String(product.low_stock) }),
      el("td", {}, [el("span", { class: "pill " + (product.active ? "pill-ok" : "pill-hidden"), text: product.active ? "Active" : "Hidden" })]),
      el("td", { class: "actions-cell" }, [
        el("button", { class: "button button-ghost button-small", type: "button", "data-stock-action": "adjust", "data-id": product.id, "aria-label": "Adjust stock for " + product.name, text: "Adjust" }),
        el("button", { class: "button button-ghost button-small", type: "button", "data-stock-action": "edit", "data-id": product.id, "aria-label": "Edit " + product.name, text: "Edit" })
      ])
    ]);
  }

  function renderStock() {
    var body = $("#stock-body");
    if (!body) return;
    clear(body);
    if (!state.products.length) {
      body.appendChild(el("tr", {}, [el("td", { colspan: "7", class: "muted-cell", text: "No products yet. Add your first product to start selling." })]));
      return;
    }
    state.products.forEach(function (product) { body.appendChild(stockRow(product)); });
  }

  function openStockDialog(product) {
    state.stockTarget = product.id;
    setText("stock-product-name", product.name + " — " + product.stock + " in stock, alert level " + product.low_stock + ".");
    $("#stock-mode").value = "set";
    $("#stock-qty").value = String(product.stock);
    $("#stock-note").value = "";
    setStatus("stock-form-status", "", false);
    setBusy($("#stock-submit"), false);
    var dialog = $("#stock-dialog");
    if (!dialog.open) dialog.showModal();
    var qty = $("#stock-qty");
    if (qty) { qty.focus(); qty.select(); }
  }

  function submitStock(event) {
    event.preventDefault();
    var product = productById(state.stockTarget);
    if (!product) return;
    var mode = $("#stock-mode").value;
    var qty = wholeNumber($("#stock-qty").value, 0);
    if (qty === null) { setStatus("stock-form-status", "Enter a whole number for the quantity.", true); return; }
    if (mode !== "set" && qty < 1) { setStatus("stock-form-status", "Add or remove at least one unit.", true); return; }
    var body = { note: $("#stock-note").value.trim() };
    if (mode === "set") body.set = qty;
    else if (mode === "add") body.delta = qty;
    else body.delta = -qty;
    var button = $("#stock-submit");
    setBusy(button, true);
    setStatus("stock-form-status", "Saving stock…", false);
    api("POST", "/api/admin/products/" + encodeURIComponent(product.id) + "/stock", body).then(function (data) {
      setBusy(button, false);
      $("#stock-dialog").close();
      setStatus("app-status", data.product.name + " stock is now " + data.product.stock + ".", false);
      return refreshAll(false);
    }).catch(function (error) {
      setBusy(button, false);
      if (!handleAuthFailure(error)) setStatus("stock-form-status", error.message || "Could not update stock.", true);
    });
  }

  function openEditDialog(product) {
    state.editTarget = product.id;
    setText("edit-dialog-title", "Edit " + product.name);
    $("#edit-name").value = product.name;
    $("#edit-category").value = product.category;
    $("#edit-price").value = String(product.price_paise / 100);
    $("#edit-compare").value = product.compare_at_paise ? String(product.compare_at_paise / 100) : "";
    $("#edit-low").value = String(product.low_stock);
    $("#edit-badge").value = product.badge || "";
    $("#edit-description").value = product.description || "";
    $("#edit-active").checked = Boolean(product.active);
    openLooks("edit-looks", "edit-form-status", product.image, product.colors);
    setStatus("edit-form-status", "", false);
    setBusy($("#edit-submit"), false);
    var dialog = $("#edit-dialog");
    if (!dialog.open) dialog.showModal();
  }

  function submitEdit(event) {
    event.preventDefault();
    var id = state.editTarget;
    if (!id) return;
    var name = $("#edit-name").value.trim();
    var category = $("#edit-category").value.trim();
    var pricePaise = rupeesToPaise($("#edit-price").value);
    var compareRaw = $("#edit-compare").value.trim();
    var comparePaise = compareRaw ? rupeesToPaise(compareRaw) : null;
    var low = wholeNumber($("#edit-low").value, 0);
    if (!name || !category) { setStatus("edit-form-status", "Name and category are required.", true); return; }
    if (pricePaise === null || pricePaise < 100) { setStatus("edit-form-status", "Enter a price of at least ₹1.", true); return; }
    if (compareRaw && comparePaise === null) { setStatus("edit-form-status", "Compare-at must be a rupee amount or left blank.", true); return; }
    if (low === null) { setStatus("edit-form-status", "Low-stock alert level must be a whole number.", true); return; }
    var looks = readLooks();
    if (!looks) return;
    var payload = {
      image: looks.image, colors: looks.colors,
      name: name, category: category, price_paise: pricePaise, compare_at_paise: comparePaise,
      low_stock: low, badge: $("#edit-badge").value.trim(), description: $("#edit-description").value.trim(),
      active: $("#edit-active").checked
    };
    var button = $("#edit-submit");
    setBusy(button, true);
    setStatus("edit-form-status", "Saving…", false);
    api("PATCH", "/api/admin/products/" + encodeURIComponent(id), payload).then(function (data) {
      setBusy(button, false);
      $("#edit-dialog").close();
      setStatus("app-status", data.product.name + " was updated.", false);
      return refreshAll(false);
    }).catch(function (error) {
      setBusy(button, false);
      if (!handleAuthFailure(error)) setStatus("edit-form-status", error.message || "Could not update the product.", true);
    });
  }

  function openAddDialog() {
    $("#add-id").value = "";
    $("#add-name").value = "";
    $("#add-category").value = "";
    $("#add-price").value = "";
    $("#add-stock").value = "0";
    $("#add-low").value = "5";
    $("#add-badge").value = "";
    $("#add-sizes").value = "";
    $("#add-description").value = "";
    openLooks("add-looks", "add-form-status", "", [{ name: "Standard", hex: "#cdb998" }]);
    setStatus("add-form-status", "", false);
    setBusy($("#add-submit"), false);
    var dialog = $("#add-dialog");
    if (!dialog.open) dialog.showModal();
    var first = $("#add-id");
    if (first) first.focus();
  }

  function submitAdd(event) {
    event.preventDefault();
    var id = $("#add-id").value.trim().toLowerCase();
    var name = $("#add-name").value.trim();
    var category = $("#add-category").value.trim();
    var pricePaise = rupeesToPaise($("#add-price").value);
    var stock = wholeNumber($("#add-stock").value, 0);
    var low = wholeNumber($("#add-low").value, 0);
    if (!/^[a-z0-9][a-z0-9-]{1,39}$/.test(id)) { setStatus("add-form-status", "Product id must be a lowercase slug like linen-scarf.", true); return; }
    if (!name || !category) { setStatus("add-form-status", "Name and category are required.", true); return; }
    if (pricePaise === null || pricePaise < 100) { setStatus("add-form-status", "Enter a price of at least ₹1.", true); return; }
    if (stock === null) { setStatus("add-form-status", "Opening stock must be a whole number.", true); return; }
    if (low === null) { setStatus("add-form-status", "Low-stock alert level must be a whole number.", true); return; }
    var looks = readLooks();
    if (!looks) return;
    var payload = {
      image: looks.image, colors: looks.colors,
      id: id, name: name, category: category, price_paise: pricePaise, stock: stock,
      low_stock: low, badge: $("#add-badge").value.trim(), description: $("#add-description").value.trim(), active: true
    };
    var sizes = $("#add-sizes").value.split(",").map(function (entry) { return entry.trim(); }).filter(function (entry) { return entry.length > 0; });
    if (sizes.length) payload.sizes = sizes;
    var button = $("#add-submit");
    setBusy(button, true);
    setStatus("add-form-status", "Creating product…", false);
    api("POST", "/api/admin/products", payload).then(function (data) {
      setBusy(button, false);
      $("#add-dialog").close();
      setStatus("app-status", data.product.name + " was added with " + data.product.stock + " in stock.", false);
      return refreshAll(false);
    }).catch(function (error) {
      setBusy(button, false);
      if (!handleAuthFailure(error)) setStatus("add-form-status", error.message || "Could not create the product.", true);
    });
  }

  // -- invoices ------------------------------------------------------------

  function loadInvoices() {
    var filterNode = $("#invoice-filter");
    var filter = filterNode ? filterNode.value : "";
    var path = "/api/admin/invoices" + (filter ? "?status=" + encodeURIComponent(filter) : "");
    return api("GET", path).then(function (data) {
      state.invoices = data.invoices || [];
      renderInvoices();
    });
  }

  function renderInvoices() {
    var body = $("#invoice-body");
    if (!body) return;
    clear(body);
    if (!state.invoices.length) {
      body.appendChild(el("tr", {}, [el("td", { colspan: "8", class: "muted-cell", text: "No invoices to show yet." })]));
      return;
    }
    state.invoices.forEach(function (invoice) { body.appendChild(invoiceRow(invoice)); });
  }

/*__INVOICE_ROWS__*/

  function openInvoice(id) {
    api("GET", "/api/admin/invoices/" + encodeURIComponent(id)).then(function (data) {
      state.viewInvoice = data.invoice;
      renderInvoiceView();
      setStatus("invoice-view-status", "", false);
      var dialog = $("#invoice-view-dialog");
      if (!dialog.open) dialog.showModal();
    }).catch(function (error) {
      if (!handleAuthFailure(error)) setStatus("app-status", "Could not open the invoice: " + (error.message || "request failed"), true);
    });
  }

  function renderInvoiceView() {
    var invoice = state.viewInvoice;
    var root = $("#invoice-view");
    if (!invoice || !root) return;
    clear(root);
    var head = el("div", { class: "invoice-paper-head" }, [
      el("div", {}, [
        el("p", { class: "invoice-brand", text: /*__STORE_NAME__*/ }),
        el("p", { class: "muted", text: "Owner invoice · " + (invoice.source === "manual" ? "In-store sale" : "Online order") })
      ]),
      el("div", {}, [
        el("p", { class: "invoice-meta", text: invoice.number }),
        el("p", { class: "invoice-meta", text: dateTime(invoice.created_at) }),
        el("span", { class: "pill pill-" + invoice.status, text: invoice.status === "void" ? "Void" : "Paid" })
      ])
    ]);
    var details = [el("p", { text: "Customer: " + (invoice.customer_name || "Guest") })];
    if (invoice.customer_email) details.push(el("p", { text: "Email: " + invoice.customer_email }));
    if (invoice.notes) details.push(el("p", { text: "Notes: " + invoice.notes }));
    if (invoice.voided_at) details.push(el("p", { text: "Voided: " + dateTime(invoice.voided_at) }));
    var labels = ["Item", "Size", "Colour", "Qty", "Unit", "Line total"];
    var rows = (invoice.items || []).map(function (item) {
      return el("tr", {}, [
        el("td", { text: item.name }),
        el("td", { text: item.size || "—" }),
        el("td", { text: item.color || "—" }),
        el("td", { class: "num", text: String(item.qty) }),
        el("td", { class: "num", text: money(item.unit_price_paise) }),
        el("td", { class: "num", text: money(item.line_total_paise) })
      ]);
    });
    var table = el("table", {}, [
      el("thead", {}, [el("tr", {}, labels.map(function (label, index) { return el("th", { scope: "col", class: index >= 3 ? "num" : "", text: label }); }))]),
      el("tbody", {}, rows)
    ]);
    var totals = el("div", { class: "invoice-totals" }, [
      el("div", {}, [el("span", { text: "Subtotal" }), el("span", { text: money(invoice.subtotal_paise) })]),
      el("div", {}, [el("span", { text: "Discount" }), el("span", { text: money(invoice.discount_paise) })]),
      el("div", { class: "grand" }, [el("span", { text: "Total" }), el("span", { text: money(invoice.total_paise) })])
    ]);
    var foot = invoice.status === "void"
      ? "This invoice was voided and its stock returned to the shelf. It is excluded from sales totals."
      : "Recorded in the owner console. Stock was reserved when this invoice was created.";
    root.appendChild(el("div", { class: "invoice-paper" }, [head, el("div", {}, details), table, totals, el("p", { class: "invoice-foot", text: foot })]));
    var voidButton = $("#void-invoice");
    if (voidButton) voidButton.hidden = invoice.status !== "paid";
    var printButton = $("#print-invoice");
    if (printButton) printButton.hidden = false;
  }

  function voidInvoice(id) {
    var known = null;
    state.invoices.forEach(function (invoice) { if (invoice.id === id) known = invoice; });
    var label = known ? known.number : "this invoice";
    if (!window.confirm("Void " + label + "? Stock returns to the shelf and the sale leaves your totals.")) return;
    api("POST", "/api/admin/invoices/" + encodeURIComponent(id) + "/void", {}).then(function (data) {
      state.viewInvoice = data.invoice;
      setStatus("app-status", data.invoice.number + " was voided and its stock restored.", false);
      setStatus("invoice-view-status", "Invoice voided and stock restored.", false);
      return refreshAll(false).then(function () {
        var dialog = $("#invoice-view-dialog");
        if (dialog && dialog.open) renderInvoiceView();
      });
    }).catch(function (error) {
      if (!handleAuthFailure(error)) setStatus("app-status", "Could not void the invoice: " + (error.message || "request failed"), true);
    });
  }

  function addInvoiceLine() {
    var wrap = $("#invoice-lines");
    if (!wrap) return;
    var select = el("select", { class: "line-product", "aria-label": "Product" });
    state.products.filter(function (product) { return product.active; }).forEach(function (product) {
      select.appendChild(el("option", { value: product.id, text: product.name + " — " + money(product.price_paise) + " (" + product.stock + " in stock)" }));
    });
    var size = el("select", { class: "line-size", "aria-label": "Size" });
    var color = el("select", { class: "line-color", "aria-label": "Colour" });
    var fillChoices = function () {
      var product = productById(select.value);
      clear(size);
      clear(color);
      ((product && product.sizes) || []).forEach(function (name) { size.appendChild(el("option", { value: name, text: name })); });
      ((product && product.colors) || []).forEach(function (entry) { color.appendChild(el("option", { value: entry.name, text: entry.name })); });
    };
    select.addEventListener("change", fillChoices);
    fillChoices();
    var qty = el("input", { class: "line-qty", type: "number", min: "1", max: "50", step: "1", value: "1", "aria-label": "Quantity", inputmode: "numeric" });
    var remove = el("button", { class: "icon-button", type: "button", "aria-label": "Remove item line", text: "×" });
    var row = el("div", { class: "invoice-line" }, [select, size, color, qty, remove]);
    remove.addEventListener("click", function () {
      if (wrap.children.length > 1) {
        wrap.removeChild(row);
      } else {
        setStatus("invoice-form-status", "An invoice needs at least one item line.", true);
      }
    });
    wrap.appendChild(row);
  }

  function openInvoiceDialog() {
    var active = state.products.filter(function (product) { return product.active; });
    if (!active.length) { setStatus("app-status", "Add an active product before creating a manual invoice.", true); return; }
    $("#inv-customer").value = "";
    $("#inv-email").value = "";
    $("#inv-notes").value = "";
    $("#inv-discount").value = "0";
    clear($("#invoice-lines"));
    addInvoiceLine();
    setStatus("invoice-form-status", "", false);
    setBusy($("#invoice-submit"), false);
    var dialog = $("#invoice-dialog");
    if (!dialog.open) dialog.showModal();
  }

  function submitInvoice(event) {
    event.preventDefault();
    var items = [];
    var problem = "";
    $$(".invoice-line", $("#invoice-lines")).forEach(function (line) {
      var select = $(".line-product", line);
      var qty = wholeNumber($(".line-qty", line).value, 1);
      if (!select || !select.value) { problem = "Choose a product for every line."; return; }
      if (qty === null || qty > 50) { problem = "Each quantity must be a whole number from 1 to 50."; return; }
      items.push({ product_id: select.value, size: $(".line-size", line).value, color: $(".line-color", line).value, qty: qty });
    });
    if (problem) { setStatus("invoice-form-status", problem, true); return; }
    if (!items.length) { setStatus("invoice-form-status", "Add at least one item line.", true); return; }
    var discountPaise = rupeesToPaise($("#inv-discount").value || "0");
    if (discountPaise === null) { setStatus("invoice-form-status", "Enter the discount as rupees, for example 250.", true); return; }
    var payload = {
      items: items,
      customer_name: $("#inv-customer").value.trim(),
      customer_email: $("#inv-email").value.trim(),
      notes: $("#inv-notes").value.trim(),
      discount_paise: discountPaise
    };
    var button = $("#invoice-submit");
    setBusy(button, true);
    setStatus("invoice-form-status", "Creating invoice…", false);
    api("POST", "/api/admin/invoices", payload).then(function (data) {
      setBusy(button, false);
      $("#invoice-dialog").close();
      setStatus("app-status", "Invoice " + data.invoice.number + " created for " + money(data.invoice.total_paise) + ".", false);
      return refreshAll(false);
    }).catch(function (error) {
      setBusy(button, false);
      if (!handleAuthFailure(error)) setStatus("invoice-form-status", error.message || "Could not create the invoice.", true);
    });
  }

  // -- wiring --------------------------------------------------------------

  function bindEvents() {
    $("#login-form").addEventListener("submit", function (event) {
      event.preventDefault();
      var input = $("#login-passcode");
      var button = $("#login-submit");
      var passcode = input.value;
      if (!passcode) { setStatus("login-status", "Enter the owner passcode.", true); input.focus(); return; }
      setBusy(button, true);
      setStatus("login-status", "Signing in…", false);
      api("POST", "/api/admin/login", { passcode: passcode }, { anonymous: true }).then(function (data) {
        state.token = data.session.token;
        try { window.sessionStorage.setItem(TOKEN_KEY, state.token); } catch (error) { /* storage blocked */ }
        input.value = "";
        setBusy(button, false);
        setStatus("login-status", "", false);
        showApp();
        setStatus("app-status", "Signed in. Loading your store…", false);
        return refreshAll(true);
      }).catch(function (error) {
        setBusy(button, false);
        setStatus("login-status", error.message || "Could not sign in.", true);
        input.focus();
      });
    });

    $("#logout-button").addEventListener("click", function () {
      var finish = function () {
        clearToken();
        showLogin("");
        setStatus("login-status", "Signed out.", false);
      };
      api("POST", "/api/admin/logout").then(finish).catch(finish);
    });

    $("#refresh-button").addEventListener("click", function () { refreshAll(true); });

    $$(".tab-button").forEach(function (button) {
      button.addEventListener("click", function () { showTab(button.getAttribute("data-tab")); });
    });

    $("#stock-body").addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest("[data-stock-action]") : null;
      if (!button) return;
      var product = productById(button.getAttribute("data-id"));
      if (!product) return;
      if (button.getAttribute("data-stock-action") === "adjust") openStockDialog(product);
      else openEditDialog(product);
    });

    $("#invoice-body").addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest("[data-invoice-action]") : null;
      if (!button) return;
      var id = Number(button.getAttribute("data-id"));
      if (button.getAttribute("data-invoice-action") === "view") openInvoice(id);
      else if (button.getAttribute("data-invoice-action") === "void") voidInvoice(id);
    });

    $("#recent-invoices").addEventListener("click", function (event) {
      var button = event.target.closest ? event.target.closest("[data-open-invoice]") : null;
      if (button) openInvoice(Number(button.getAttribute("data-open-invoice")));
    });

    $("#invoice-filter").addEventListener("change", function () {
      loadInvoices().catch(function (error) {
        if (!handleAuthFailure(error)) setStatus("app-status", "Could not filter invoices: " + (error.message || "request failed"), true);
      });
    });

    $("#stock-form").addEventListener("submit", submitStock);
    $("#edit-form").addEventListener("submit", submitEdit);
    $("#add-form").addEventListener("submit", submitAdd);
    $("#invoice-form").addEventListener("submit", submitInvoice);
    $("#add-product-button").addEventListener("click", openAddDialog);
    $("#new-invoice-button").addEventListener("click", openInvoiceDialog);
    $("#add-line-button").addEventListener("click", addInvoiceLine);
    $("#print-invoice").addEventListener("click", function () { window.print(); });
    $("#void-invoice").addEventListener("click", function () {
      if (state.viewInvoice) voidInvoice(state.viewInvoice.id);
    });

    document.addEventListener("click", function (event) {
      var closer = event.target.closest ? event.target.closest("[data-close]") : null;
      if (!closer) return;
      var dialog = document.getElementById(closer.getAttribute("data-close"));
      if (dialog && dialog.open) dialog.close();
    });
  }

  function boot() {
    try { state.token = window.sessionStorage.getItem(TOKEN_KEY); } catch (error) { state.token = null; }
    bindEvents();
    if (!state.token) { showLogin(""); return; }
    api("GET", "/api/admin/session").then(function () {
      showApp();
      return refreshAll(false);
    }).catch(function () {
      clearToken();
      showLogin("");
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
"""

JS_INVOICE_ROWS_SAFE = r"""  function invoiceActions(invoice) {
    var actions = [
      el("button", { class: "button button-ghost button-small", type: "button", "data-invoice-action": "view", "data-id": invoice.id, "aria-label": "View invoice " + invoice.number, text: "View" })
    ];
    if (invoice.status === "paid") {
      actions.push(el("button", { class: "button button-ghost button-small", type: "button", "data-invoice-action": "void", "data-id": invoice.id, "aria-label": "Void invoice " + invoice.number, text: "Void" }));
    }
    return actions;
  }

  function invoiceRow(invoice) {
    return el("tr", { "data-invoice": invoice.id }, [
      el("th", { scope: "row", text: invoice.number }),
      el("td", { text: shortDate(invoice.created_at) }),
      el("td", { text: invoice.customer_name || "Guest" }),
      el("td", { text: invoice.source === "manual" ? "In-store" : "Online" }),
      el("td", { class: "num", text: String(invoice.item_count) }),
      el("td", { class: "num", text: money(invoice.total_paise) }),
      el("td", {}, [el("span", { class: "pill pill-" + invoice.status, text: invoice.status === "void" ? "Void" : "Paid" })]),
      el("td", { class: "actions-cell" }, invoiceActions(invoice))
    ]);
  }
"""

JS_INVOICE_ROWS_UNSAFE = r"""  function invoiceActions(invoice) {
    var html = '<button class="button button-ghost button-small" type="button" data-invoice-action="view" data-id="' + invoice.id + '">View</button>';
    if (invoice.status === "paid") {
      html += '<button class="button button-ghost button-small" type="button" data-invoice-action="void" data-id="' + invoice.id + '">Void</button>';
    }
    return html;
  }

  function invoiceRow(invoice) {
    var row = document.createElement("tr");
    row.setAttribute("data-invoice", String(invoice.id));
    row.innerHTML =
      '<th scope="row">' + invoice.number + "</th>" +
      "<td>" + shortDate(invoice.created_at) + "</td>" +
      "<td>" + (invoice.customer_name || "Guest") + "</td>" +
      "<td>" + (invoice.source === "manual" ? "In-store" : "Online") + "</td>" +
      '<td class="num">' + invoice.item_count + "</td>" +
      '<td class="num">' + money(invoice.total_paise) + "</td>" +
      '<td><span class="pill pill-' + invoice.status + '">' + (invoice.status === "void" ? "Void" : "Paid") + "</span></td>" +
      '<td class="actions-cell">' + invoiceActions(invoice) + "</td>";
    return row;
  }
"""


def render_dashboard_js(stage: int) -> str:
    js = JS_TEMPLATE.replace("/*__STORE_NAME__*/", json.dumps(STORE_NAME)).replace("/*__INVOICE_ROWS__*/", JS_INVOICE_ROWS_SAFE if stage >= 2 else JS_INVOICE_ROWS_UNSAFE)
    if "/*__" in js:
        raise RuntimeError("unreplaced dashboard JS token")
    return js
