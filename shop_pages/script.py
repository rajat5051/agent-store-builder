"""Vanilla JS for the VASTRA shop, assembled per release stage.

Release 1 ships the full shop loop (filters, quick view, bag, wishlist, 3D ring,
profile) with three intentional gaps the Verifier gate will catch: no motion
controls, a profile that stores the raw password and has no validation or
sign-out, and unnamed icon-only buttons. Release 2 closes those gaps and adds a
proactive media budget; release 3 adds the 3D pause toggle the Verifier then
demands in Gate v2.
"""

from .catalog import FREE_SHIPPING

JS_TEMPLATE = r"""(function () {
  "use strict";

  var STORAGE = {
    cart: "vastra.cart",
    wishlist: "vastra.wishlist",
    profile: "vastra.profile"
  };
  var FREE_SHIPPING = /*__FREE_SHIPPING__*/;
  var PRODUCTS = Array.isArray(window.VASTRA_PRODUCTS) ? window.VASTRA_PRODUCTS : [];
  var CURRENCY = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0
  });
  var EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
  var ICON_HEART = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path d="M12 20.6 4.2 12.9a4.8 4.8 0 0 1 0-6.9 4.9 4.9 0 0 1 7 0l.8.8.8-.8a4.9 4.9 0 0 1 7 0 4.8 4.8 0 0 1 0 6.9Z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>';
  var ICON_HEART_FULL = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path d="M12 20.6 4.2 12.9a4.8 4.8 0 0 1 0-6.9 4.9 4.9 0 0 1 7 0l.8.8.8-.8a4.9 4.9 0 0 1 7 0 4.8 4.8 0 0 1 0 6.9Z" fill="currentColor" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/></svg>';

  var $ = function (selector, scope) {
    return (scope || document).querySelector(selector);
  };
  var $$ = function (selector, scope) {
    return Array.prototype.slice.call((scope || document).querySelectorAll(selector));
  };
  var money = function (value) {
    return CURRENCY.format(value);
  };
  var byId = function (id) {
    return PRODUCTS.find(function (product) {
      return product.id === id;
    });
  };

  function load(key, fallback) {
    try {
      var raw = window.localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (error) {
      return fallback;
    }
  }

  function save(key, value) {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {
      /* storage unavailable: keep this session in memory only */
    }
  }

  var cart = load(STORAGE.cart, []).filter(function (line) {
    return line && line.qty > 0 && byId(line.id);
  }).map(function (line) {
    line.color = pickColor(byId(line.id), line.color).name;
    return line;
  });
  var wishlist = load(STORAGE.wishlist, []).filter(function (id) {
    return byId(id);
  });
  var activeFilter = "All";

  function pickColor(product, name) {
    return product.colors.find(function (color) { return color.name === name; }) || product.colors[0];
  }

  function colorImage(product, name) {
    return pickColor(product, name).image || product.image;
  }

  function swatches(product, active) {
    return product.colors.map(function (color) {
      var on = color.name === active;
      return '<button class="swatch-option" type="button" data-color="' + color.name + '" aria-pressed="' + on + '" aria-label="' + product.name + " in " + color.name + '" title="' + color.name + '"><span class="swatch" style="background:' + color.hex + '" aria-hidden="true"></span></button>';
    }).join("");
  }

  function productCard(product) {
    var first = product.colors[0].name;
    var saved = wishlist.indexOf(product.id) !== -1;
    var compare = product.compareAt ? " <s>" + money(product.compareAt) + "</s>" : "";
    var defaultSize = product.sizes[Math.min(1, product.sizes.length - 1)];
    return [
      '<article class="product-card" data-category="' + product.category + '">',
      '  <div class="card-media">',
      '    <img src="' + colorImage(product, first) + '" alt="' + product.name + " in " + first + '" width="600" height="750"/*__CARD_ATTRS__*/>',
      product.badge ? '    <span class="badge">' + product.badge + "</span>" : "",
      '    <button class="wish-button" type="button" data-wish="' + product.id + '" aria-pressed="' + saved + '" aria-label="Save ' + product.name + ' to wishlist">' + (saved ? ICON_HEART_FULL : ICON_HEART) + "</button>",
      "  </div>",
      '  <div class="product-info">',
      '    <p class="product-category">' + product.category + "</p>",
      "    <h3>" + product.name + "</h3>",
      '    <p class="price">' + money(product.price) + compare + "</p>",
      product.colors.length > 1 ? '    <div class="card-colors" role="group" aria-label="Colours for ' + product.name + '" data-colors-for="' + product.id + '">' + swatches(product, first) + "</div>" : "",
      '    <div class="card-actions">',
      '      <button class="button button-primary button-small" type="button" data-view="' + product.id + '">Quick view</button>',
      '      <button class="button button-ghost button-small" type="button" data-add="' + product.id + '" data-size="' + defaultSize + '" data-color="' + first + '">Add to bag</button>',
      "    </div>",
      "  </div>",
      "</article>"
    ].join("\n");
  }

  function renderProducts() {
    var grid = $("#product-grid");
    if (!grid) return;
    var visible = activeFilter === "All"
      ? PRODUCTS
      : PRODUCTS.filter(function (product) {
          return product.category === activeFilter;
        });
    grid.innerHTML = visible.map(productCard).join("");
    var status = $("#collection-status");
    if (status) {
      status.textContent = "Showing " + visible.length + " of " + PRODUCTS.length + " products" + (activeFilter === "All" ? "" : " in " + activeFilter);
    }
    $$(".filter-chip").forEach(function (chip) {
      chip.setAttribute("aria-pressed", String(chip.dataset.filter === activeFilter));
    });
  }

  function bindFilters() {
    $$(".filter-chip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        activeFilter = chip.dataset.filter || "All";
        renderProducts();
      });
    });
  }

  function toggleWishlist(id) {
    if (!byId(id)) return;
    var saved = wishlist.indexOf(id) !== -1;
    wishlist = saved
      ? wishlist.filter(function (entry) {
          return entry !== id;
        })
      : wishlist.concat(id);
    save(STORAGE.wishlist, wishlist);
    $$('[data-wish="' + id + '"]').forEach(function (button) {
      button.setAttribute("aria-pressed", String(!saved));
      button.innerHTML = saved ? ICON_HEART : ICON_HEART_FULL;
    });
    /*__CHIME_WISH__*/
    syncProfileCounts();
  }

  function cartCount() {
    return cart.reduce(function (sum, line) {
      return sum + line.qty;
    }, 0);
  }

  function cartTotal() {
    return cart.reduce(function (sum, line) {
      var product = byId(line.id);
      return product ? sum + product.price * line.qty : sum;
    }, 0);
  }

  function persistCart() {
    save(STORAGE.cart, cart);
  }

  function openCart() {
    var dialog = $("#cart-dialog");
    if (dialog && !dialog.open) dialog.showModal();
  }

  function addToCart(id, size, color) {
    var product = byId(id);
    if (!product) return;
    var chosen = product.sizes.indexOf(size) !== -1 ? size : product.sizes[0];
    var shade = pickColor(product, color).name;
    var existing = cart.find(function (line) {
      return line.id === id && line.size === chosen && line.color === shade;
    });
    if (existing) {
      existing.qty += 1;
    } else {
      cart.push({ id: id, size: chosen, color: shade, qty: 1 });
    }
    persistCart();
    renderCart();
    openCart();
    /*__CHIME_CART__*/
  }

  function changeQty(id, size, color, delta) {
    var line = cart.find(function (entry) {
      return entry.id === id && entry.size === size && entry.color === color;
    });
    if (!line) return;
    line.qty += delta;
    if (line.qty < 1) {
      cart = cart.filter(function (entry) {
        return entry !== line;
      });
    }
    persistCart();
    renderCart();
  }

  function removeFromCart(id, size, color) {
    cart = cart.filter(function (entry) {
      return !(entry.id === id && entry.size === size && entry.color === color);
    });
    persistCart();
    renderCart();
  }

  function renderCart() {
    var list = $("#cart-items");
    if (!list) return;
    list.innerHTML = cart.map(function (line) {
      var product = byId(line.id);
      if (!product) return "";
      var about = product.name + ", size " + line.size + ", " + line.color;
      var keys = 'data-id="' + product.id + '" data-size="' + line.size + '" data-color="' + line.color + '"';
      return [
        '<li class="cart-line">',
        '  <img src="' + colorImage(product, line.color) + '" alt="" width="60" height="75">',
        '  <div class="cart-line-info">',
        '    <p class="cart-line-name">' + product.name + "</p>",
        '    <p class="muted">' + (line.size === "One Size" ? line.size : "Size " + line.size) + " · " + line.color + " · " + money(product.price) + "</p>",
        '    <div class="qty" role="group" aria-label="Quantity for ' + about + '">',
        '      <button class="qty-button" type="button" data-qty="-1" ' + keys + ' aria-label="Decrease quantity of ' + about + '">−</button>',
        "      <span>" + line.qty + "</span>",
        '      <button class="qty-button" type="button" data-qty="1" ' + keys + ' aria-label="Increase quantity of ' + about + '">+</button>',
        "    </div>",
        "  </div>",
        '  <div class="cart-line-end">',
        "    <p>" + money(product.price * line.qty) + "</p>",
        '    <button class="text-button" type="button" data-remove ' + keys + ' aria-label="Remove ' + about + ' from bag">Remove</button>',
        "  </div>",
        "</li>"
      ].join("\n");
    }).join("");

    var total = cartTotal();
    var count = cartCount();
    var subtotal = $("#cart-subtotal");
    if (subtotal) subtotal.textContent = money(total);
    var countBadge = $("#cart-count");
    if (countBadge) countBadge.textContent = String(count);
    var empty = $("#cart-empty");
    if (empty) empty.hidden = cart.length > 0;
    var shipBar = $("#ship-bar");
    if (shipBar) shipBar.style.width = Math.min(100, Math.round((total / FREE_SHIPPING) * 100)) + "%";
    var shipNote = $("#ship-note");
    if (shipNote) {
      if (total === 0) {
        shipNote.textContent = "Free shipping on orders over " + money(FREE_SHIPPING) + ".";
      } else if (total < FREE_SHIPPING) {
        shipNote.textContent = "Add " + money(FREE_SHIPPING - total) + " more for free shipping.";
      } else {
        shipNote.textContent = "You have unlocked free shipping.";
      }
    }
    syncProfileCounts();
  }

  function bindCart() {
    var openButton = $("#cart-open");
    if (openButton) openButton.addEventListener("click", openCart);
    var list = $("#cart-items");
    if (list) {
      list.addEventListener("click", function (event) {
        var qtyButton = event.target.closest("[data-qty]");
        if (qtyButton) {
          changeQty(qtyButton.dataset.id, qtyButton.dataset.size, qtyButton.dataset.color, Number(qtyButton.dataset.qty));
          return;
        }
        var removeButton = event.target.closest("[data-remove]");
        if (removeButton) removeFromCart(removeButton.dataset.id, removeButton.dataset.size, removeButton.dataset.color);
      });
    }
    var checkout = $("#cart-checkout");
    if (checkout) {
      checkout.addEventListener("click", function () {
        var note = $("#cart-note");
        if (!note) return;
        if (!cart.length) {
          note.textContent = "Your bag is empty — add something first.";
          return;
        }
        note.textContent = "Demo checkout: " + cartCount() + (cartCount() === 1 ? " item" : " items") + " reserved for 15 minutes. No payment is taken on this demo.";
      });
    }
  }

  var quickState = { id: null, size: null, color: null };

  function openProduct(id, color) {
    var product = byId(id);
    var dialog = $("#product-dialog");
    var detail = $("#product-detail");
    if (!product || !dialog || !detail) return;
    var defaultSize = product.sizes.indexOf("M") !== -1 ? "M" : product.sizes[0];
    var shade = pickColor(product, color).name;
    quickState = { id: product.id, size: defaultSize, color: shade };
    var compare = product.compareAt ? " <s>" + money(product.compareAt) + "</s>" : "";
    var colourOptions = product.colors.map(function (color) {
      return '<button class="color-option" type="button" data-color="' + color.name + '" aria-pressed="' + (color.name === shade) + '"><span class="swatch" style="background:' + color.hex + '" aria-hidden="true"></span>' + color.name + "</button>";
    }).join("");
    var sizeOptions = product.sizes.map(function (size) {
      return '<button class="size-option" type="button" data-size="' + size + '" aria-pressed="' + (size === defaultSize) + '">' + size + "</button>";
    }).join("");
    detail.innerHTML = [
      '<div class="quick-media">',
      '  <img id="quick-image" src="' + colorImage(product, shade) + '" alt="' + product.name + " in " + shade + '" width="600" height="750">',
      "</div>",
      '<div class="quick-info">',
      '  <p class="product-category">' + product.category + (product.badge ? " · " + product.badge : "") + "</p>",
      '  <h3 class="quick-name">' + product.name + "</h3>",
      '  <p class="quick-price">' + money(product.price) + compare + "</p>",
      "  <p>" + product.description + "</p>",
      '  <fieldset class="quick-colors">',
      "    <legend>Colour</legend>",
      "    " + colourOptions,
      "  </fieldset>",
      '  <fieldset class="quick-sizes">',
      "    <legend>Size</legend>",
      "    " + sizeOptions,
      "  </fieldset>",
      '  <button class="button button-primary" id="add-to-bag" type="button">Add to bag — ' + money(product.price) + "</button>",
      '  <p class="quick-note" id="quick-note" role="status" aria-live="polite"></p>',
      "</div>"
    ].join("\n");
    if (!dialog.open) dialog.showModal();
  }

  function bindQuickView() {
    var detail = $("#product-detail");
    if (!detail) return;
    detail.addEventListener("click", function (event) {
      var sizeButton = event.target.closest(".size-option");
      if (sizeButton) {
        quickState.size = sizeButton.dataset.size;
        $$(".size-option", detail).forEach(function (button) {
          button.setAttribute("aria-pressed", String(button === sizeButton));
        });
        var note = $("#quick-note");
        if (note) note.textContent = "";
        return;
      }
      var colorButton = event.target.closest(".color-option");
      if (colorButton && quickState.id) {
        var product = byId(quickState.id);
        quickState.color = colorButton.dataset.color;
        $$(".color-option", detail).forEach(function (button) {
          button.setAttribute("aria-pressed", String(button === colorButton));
        });
        var image = $("#quick-image");
        if (image && product) {
          image.src = colorImage(product, quickState.color);
          image.alt = product.name + " in " + quickState.color;
        }
        return;
      }
      var addButton = event.target.closest("#add-to-bag");
      if (addButton && quickState.id) {
        var dialog = $("#product-dialog");
        if (dialog && dialog.open) dialog.close();
        addToCart(quickState.id, quickState.size, quickState.color);
      }
    });
  }

  function bindProductActions() {
    document.addEventListener("click", function (event) {
      var target = event.target;
      if (!(target instanceof Element)) return;
      var swatch = target.closest(".swatch-option");
      if (swatch) {
        var card = swatch.closest(".product-card");
        var item = byId(swatch.parentNode.dataset.colorsFor);
        if (!card || !item) return;
        $$(".swatch-option", card).forEach(function (button) {
          button.setAttribute("aria-pressed", String(button === swatch));
        });
        var picture = $(".card-media img", card);
        picture.src = colorImage(item, swatch.dataset.color);
        picture.alt = item.name + " in " + swatch.dataset.color;
        $("[data-add]", card).dataset.color = swatch.dataset.color;
        return;
      }
      var viewButton = target.closest("[data-view]");
      if (viewButton) {
        var chosen = viewButton.closest(".product-card");
        openProduct(viewButton.dataset.view, chosen ? $("[data-add]", chosen).dataset.color : null);
        return;
      }
      var wishButton = target.closest("[data-wish]");
      if (wishButton) {
        toggleWishlist(wishButton.dataset.wish);
        return;
      }
      var addButton = target.closest("[data-add]");
      if (addButton) {
        addToCart(addButton.dataset.add, addButton.dataset.size, addButton.dataset.color);
        return;
      }
      var productButton = target.closest(".ring-card[data-product], .shot-button[data-product]");
      if (productButton) openProduct(productButton.dataset.product);
    });
  }

  function bindDialogs() {
    var pairs = [
      ["product-close", "product-dialog"],
      ["cart-close", "cart-dialog"],
      ["profile-close", "profile-dialog"]
    ];
    pairs.forEach(function (pair) {
      var button = document.getElementById(pair[0]);
      var dialog = document.getElementById(pair[1]);
      if (button && dialog) {
        button.addEventListener("click", function () {
          dialog.close();
        });
      }
    });
    $$("dialog").forEach(function (dialog) {
      dialog.addEventListener("click", function (event) {
        if (event.target === dialog) dialog.close();
      });
    });
  }

  function bindMenu() {
    var toggle = $("#menu-toggle");
    var nav = $("#site-nav");
    if (!toggle || !nav) return;
    var setOpen = function (open) {
      toggle.setAttribute("aria-expanded", String(open));
      toggle.textContent = open ? "Close" : "Menu";
      nav.classList.toggle("is-open", open);
    };
    toggle.addEventListener("click", function () {
      setOpen(toggle.getAttribute("aria-expanded") !== "true");
    });
    $$("a", nav).forEach(function (link) {
      link.addEventListener("click", function () {
        setOpen(false);
      });
    });
  }

  function bindHeader() {
    var header = $("#site-header");
    if (!header) return;
    var onScroll = function () {
      header.classList.toggle("is-scrolled", window.scrollY > 24);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  function bindNewsletter() {
    var form = $("#newsletter-form");
    var note = $("#newsletter-note");
    if (!form || !note) return;
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = $("#newsletter-email");
      var value = input ? input.value.trim() : "";
      if (!EMAIL_PATTERN.test(value)) {
        note.textContent = "Please enter a valid email so we know where to send the next drop.";
        if (input) input.focus();
        return;
      }
      note.textContent = "You are on the list — first dibs on the next drop lands at " + value + ".";
      form.reset();
    });
  }

  function bindReveal() {
    var items = $$("[data-reveal]");
    if (!items.length) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) {
      items.forEach(function (item) {
        item.classList.add("is-visible");
      });
      return;
    }
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12 });
    items.forEach(function (item) {
      observer.observe(item);
    });
  }

  function syncProfileCounts() {
    var bag = $("#profile-bag-count");
    var saved = $("#profile-wish-count");
    if (bag) bag.textContent = String(cartCount());
    if (saved) saved.textContent = String(wishlist.length);
  }

/*__PROFILE_BLOCK__*/

/*__MOTION_BLOCK__*/

/*__SOUND_BLOCK__*/

  var ringReduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  var ringAngle = 0;
  var ringHover = false;
  var ringDragging = false;
  var ringLastX = 0;
  var ringLastTime = 0;
/*__RING_PAUSE_VAR__*/

  function drawRing() {
    var ring = $("#ring");
    if (ring) ring.style.transform = "translateZ(-300px) rotateY(" + ringAngle.toFixed(2) + "deg)";
  }

  function stepRing(angle) {
    ringAngle += angle;
    drawRing();
  }

  // The page is built once, but the owner can change products later. This puts the current
  // name, price and photo on the rotating stage and the lookbook, and replaces hidden products.
  function syncFeatured(selector) {
    var slots = $$(selector);
    var kept = slots.map(function (slot) { return byId(slot.dataset.product); });
    var spare = PRODUCTS.filter(function (product) { return kept.indexOf(product) === -1; });
    slots.forEach(function (slot, index) {
      var product = kept[index] || spare.shift();
      slot.hidden = !product;
      if (!product) return;
      slot.dataset.product = product.id;
      var picture = $("img", slot);
      if (picture) {
        picture.src = colorImage(product);
        slot.setAttribute("aria-label", "Quick view " + product.name);
        $(".ring-name", slot).textContent = product.name;
        $(".ring-price", slot).textContent = money(product.price);
      } else {
        slot.lastChild.textContent = " " + product.name;
      }
    });
  }

  function bindRing() {
    var stage = $("#ring-stage");
    var ring = $("#ring");
    if (!stage || !ring) return;
    var cards = $$(".ring-card", ring).filter(function (card) { return !card.hidden; });
    if (!cards.length) return;
    var step = 360 / cards.length;
    cards.forEach(function (card, index) {
      card.style.transform = "rotateY(" + (index * step) + "deg) translateZ(300px)";
    });
    drawRing();
    var prev = $("#ring-prev");
    var next = $("#ring-next");
    if (prev) {
      prev.addEventListener("click", function () {
        stepRing(step);
      });
    }
    if (next) {
      next.addEventListener("click", function () {
        stepRing(-step);
      });
    }
    stage.addEventListener("pointerdown", function (event) {
      ringDragging = true;
      ringLastX = event.clientX;
      ring.classList.add("is-dragging");
      if (stage.setPointerCapture) stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener("pointermove", function (event) {
      if (!ringDragging) return;
      stepRing((event.clientX - ringLastX) * 0.45);
      ringLastX = event.clientX;
    });
    var endDrag = function () {
      ringDragging = false;
      ring.classList.remove("is-dragging");
    };
    stage.addEventListener("pointerup", endDrag);
    stage.addEventListener("pointercancel", endDrag);
    stage.addEventListener("pointerenter", function () {
      ringHover = true;
    });
    stage.addEventListener("pointerleave", function () {
      ringHover = false;
    });
    stage.addEventListener("keydown", function (event) {
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        stepRing(step);
      }
      if (event.key === "ArrowRight") {
        event.preventDefault();
        stepRing(-step);
      }
    });
    /*__RING_TOGGLE_WIRING__*/
    var tick = function (time) {
      if (!ringLastTime) ringLastTime = time;
      var delta = Math.min(64, time - ringLastTime);
      ringLastTime = time;
      var running = /*__RING_PAUSE_COND__*/;
      if (running) {
        ringAngle -= delta * 0.016;
        drawRing();
      }
      window.requestAnimationFrame(tick);
    };
    window.requestAnimationFrame(tick);
  }

  function init() {
    document.documentElement.classList.add("js");
    renderProducts();
    renderCart();
    bindFilters();
    bindDialogs();
    bindCart();
    bindProductActions();
    bindQuickView();
    bindProfile();
    bindMenu();
    bindHeader();
    bindNewsletter();
    bindReveal();
    syncFeatured(".ring-card[data-product]");
    syncFeatured(".shot-button[data-product]");
    bindRing();
    /*__INIT_MOTION__*/
    /*__INIT_SOUND__*/
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
"""

JS_PROFILE_NAIVE = r"""  function bindProfile() {
    var openButton = $("#account-open");
    var dialog = $("#profile-dialog");
    var form = $("#profile-form");
    if (openButton && dialog) {
      openButton.addEventListener("click", function () {
        var saved = load(STORAGE.profile, null);
        if (saved) showProfile(saved);
        if (!dialog.open) dialog.showModal();
      });
    }
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        var name = $("#profile-name").value.trim();
        var email = $("#profile-email").value.trim();
        var password = $("#profile-password").value;
        localStorage.setItem(STORAGE.profile, JSON.stringify({ name: name, email: email, password: password }));
        showProfile({ name: name || "Member", email: email });
        form.reset();
      });
    }
  }

  function showProfile(profile) {
    var formWrap = $("#profile-form-wrap");
    var view = $("#profile-view");
    if (!formWrap || !view) return;
    formWrap.hidden = true;
    view.hidden = false;
    var nameEl = $("#profile-name-view");
    if (nameEl) nameEl.textContent = profile.name || "Member";
    var emailEl = $("#profile-email-view");
    if (emailEl) emailEl.textContent = profile.email || "";
    var avatar = $("#profile-avatar");
    if (avatar) avatar.textContent = (profile.name || "V").trim().charAt(0).toUpperCase();
    syncProfileCounts();
  }
"""

JS_PROFILE_SAFE = r"""  function bindProfile() {
    var openButton = $("#account-open");
    var dialog = $("#profile-dialog");
    var form = $("#profile-form");
    var note = $("#profile-note");
    var signout = $("#profile-signout");

    var showView = function (profile) {
      var formWrap = $("#profile-form-wrap");
      var view = $("#profile-view");
      if (!formWrap || !view) return;
      formWrap.hidden = true;
      view.hidden = false;
      var nameEl = $("#profile-name-view");
      var emailEl = $("#profile-email-view");
      var avatar = $("#profile-avatar");
      var sinceEl = $("#profile-since");
      if (nameEl) nameEl.textContent = profile.name;
      if (emailEl) emailEl.textContent = profile.email;
      if (avatar) avatar.textContent = profile.name.trim().charAt(0).toUpperCase();
      if (sinceEl) sinceEl.textContent = profile.since;
      syncProfileCounts();
    };

    var showForm = function () {
      var formWrap = $("#profile-form-wrap");
      var view = $("#profile-view");
      if (formWrap) formWrap.hidden = false;
      if (view) view.hidden = true;
    };

    if (openButton && dialog) {
      openButton.addEventListener("click", function () {
        var saved = load(STORAGE.profile, null);
        if (saved && saved.name && saved.email) {
          showView(saved);
        } else {
          showForm();
        }
        if (!dialog.open) dialog.showModal();
      });
    }

    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        if (!note) return;
        var nameField = $("#profile-name");
        var emailField = $("#profile-email");
        var passwordField = $("#profile-password");
        var name = nameField.value.trim();
        var email = emailField.value.trim();
        var password = passwordField.value;
        if (name.length < 2) {
          note.textContent = "Please enter your name (at least 2 characters).";
          nameField.focus();
          return;
        }
        if (!EMAIL_PATTERN.test(email)) {
          note.textContent = "Please enter a valid email address, like you@example.com.";
          emailField.focus();
          return;
        }
        if (password.length < 8) {
          note.textContent = "Use at least 8 characters for your password. It is checked here and never stored.";
          passwordField.focus();
          return;
        }
        var since = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" }).format(new Date());
        var safeProfile = { name: name, email: email, since: since };
        localStorage.setItem(STORAGE.profile, JSON.stringify(safeProfile));
        note.textContent = "Welcome, " + name + " — your profile is saved on this device. Your password was not stored.";
        form.reset();
        showView(safeProfile);
      });
    }

    if (signout) {
      signout.addEventListener("click", function () {
        localStorage.removeItem(STORAGE.profile);
        showForm();
        if (note) note.textContent = "You have been signed out. Your details were removed from this device.";
      });
    }
  }
"""

JS_MOTION = r"""  var reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  var motionPaused = reducedMotionQuery.matches;

  function syncMotion() {
    var toggle = $("#motion-toggle");
    if (toggle) {
      toggle.setAttribute("aria-pressed", String(motionPaused));
      toggle.textContent = motionPaused ? "Play motion" : "Pause motion";
    }
    $$("video[data-autoplay]").forEach(function (video) {
      if (motionPaused) {
        video.pause();
      } else {
        var played = video.play();
        if (played && typeof played.catch === "function") played.catch(function () {});
      }
    });
  }

  function bindMotion() {
    var toggle = $("#motion-toggle");
    if (toggle) {
      toggle.addEventListener("click", function () {
        motionPaused = !motionPaused;
        syncMotion();
      });
    }
    reducedMotionQuery.addEventListener("change", function (event) {
      motionPaused = event.matches;
      syncMotion();
    });
    syncMotion();
  }
"""

JS_SOUND = r"""  var soundOn = false;
  var audioCtx = null;
  var soundFadeTimer = null;

  function getAudioContext() {
    if (audioCtx) return audioCtx;
    var Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioCtx = new Ctor();
    } catch (error) {
      audioCtx = null;
    }
    return audioCtx;
  }

  function playChime(frequencies, duration, level) {
    if (!soundOn) return;
    var ctx = getAudioContext();
    if (!ctx) return;
    if (ctx.state === "suspended" && typeof ctx.resume === "function") ctx.resume();
    var now = ctx.currentTime;
    frequencies.forEach(function (frequency, index) {
      var osc = ctx.createOscillator();
      var gain = ctx.createGain();
      var start = now + index * 0.07;
      var end = start + duration;
      osc.type = index % 2 === 0 ? "sine" : "triangle";
      osc.frequency.setValueAtTime(frequency, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(level, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, end);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(end + 0.02);
    });
  }

  function fadeAmbient(on) {
    var audio = $("#ambient-sound");
    if (!audio) return;
    if (soundFadeTimer) {
      window.clearInterval(soundFadeTimer);
      soundFadeTimer = null;
    }
    if (on) {
      audio.volume = 0;
      var played = audio.play();
      if (played && typeof played.catch === "function") played.catch(function () {});
      soundFadeTimer = window.setInterval(function () {
        var next = Math.min(0.35, audio.volume + 0.03);
        audio.volume = next;
        if (next >= 0.35) {
          window.clearInterval(soundFadeTimer);
          soundFadeTimer = null;
        }
      }, 40);
    } else {
      soundFadeTimer = window.setInterval(function () {
        var next = Math.max(0, audio.volume - 0.05);
        audio.volume = next;
        if (next <= 0) {
          window.clearInterval(soundFadeTimer);
          soundFadeTimer = null;
          audio.pause();
        }
      }, 30);
    }
  }

  function syncSound() {
    var toggle = $("#sound-toggle");
    if (!toggle) return;
    var label = soundOn ? "Turn sound off" : "Turn sound on";
    toggle.setAttribute("aria-pressed", String(soundOn));
    toggle.setAttribute("aria-label", label);
    toggle.setAttribute("title", label);
  }

  function bindSound() {
    var toggle = $("#sound-toggle");
    var audio = $("#ambient-sound");
    if (!toggle || !audio) return;
    syncSound();
    toggle.addEventListener("click", function () {
      soundOn = !soundOn;
      syncSound();
      fadeAmbient(soundOn);
      if (soundOn) playChime([587.33, 880], 0.5, 0.07);
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) {
        audio.pause();
      } else if (soundOn) {
        fadeAmbient(true);
      }
    });
  }
"""

JS_RING_PAUSE_VAR = "  var ringPaused = ringReduced.matches;\n"

JS_RING_TOGGLE_WIRING = r"""const pauseButton = $("#ring-toggle");
    if (pauseButton) {
      var syncPause = function () {
        pauseButton.setAttribute("aria-pressed", String(ringPaused));
        pauseButton.textContent = ringPaused ? "Resume rotation" : "Pause rotation";
      };
      syncPause();
      pauseButton.addEventListener("click", function () {
        ringPaused = !ringPaused;
        syncPause();
      });
    }"""


def render_js(release: int) -> str:
    modern = release >= 2
    sound = release >= 4
    js = JS_TEMPLATE.replace("/*__FREE_SHIPPING__*/", str(FREE_SHIPPING))
    js = js.replace("/*__CARD_ATTRS__*/", ' loading="lazy" decoding="async"' if modern else "")
    js = js.replace("/*__PROFILE_BLOCK__*/", JS_PROFILE_SAFE if modern else JS_PROFILE_NAIVE)
    js = js.replace("/*__MOTION_BLOCK__*/", JS_MOTION if modern else "")
    js = js.replace("/*__SOUND_BLOCK__*/", JS_SOUND if sound else "")
    js = js.replace("/*__RING_PAUSE_VAR__*/", JS_RING_PAUSE_VAR if release >= 3 else "")
    js = js.replace(
        "/*__RING_PAUSE_COND__*/",
        "!ringPaused && !ringReduced.matches && !ringHover && !ringDragging"
        if release >= 3
        else "!ringReduced.matches && !ringHover && !ringDragging",
    )
    js = js.replace("    /*__RING_TOGGLE_WIRING__*/", ("    " + JS_RING_TOGGLE_WIRING) if release >= 3 else "")
    js = js.replace("    /*__INIT_MOTION__*/", "    bindMotion();" if modern else "")
    js = js.replace("    /*__INIT_SOUND__*/", "    bindSound();" if sound else "")
    js = js.replace("    /*__CHIME_CART__*/", "    playChime([587.33, 880], 0.5, 0.08);" if sound else "")
    js = js.replace(
        "    /*__CHIME_WISH__*/",
        "    playChime(saved ? [493.88] : [783.99], 0.4, 0.07);" if sound else "",
    )
    if "/*__" in js:
        raise RuntimeError("unreplaced JS template token")
    return js
