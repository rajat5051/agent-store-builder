"""Render index.html for a release stage.

Release 1 is the Coder's first pass (benchmark-informed flagship site with
three deliberate gate blockers). Release 2 fixes the blockers and adds a
proactive media budget. Release 3 adds the 3D pause toggle. Release 4 adds
the opt-in ambient soundtrack toggle and audio element.
"""

from __future__ import annotations

from html import escape

from .catalog import CATEGORIES, FREE_SHIPPING, LOOKBOOK_IDS, RING_IDS, STORE, product_by_id

def _rupees(amount: int) -> str:
    return f"₹{amount:,}"


def _escaped(value):
    if isinstance(value, str):
        return escape(value)
    if isinstance(value, list):
        return [_escaped(item) for item in value]
    if isinstance(value, dict):
        return {key: _escaped(item) for key, item in value.items()}
    return value


def render_html(release: int) -> str:
    s = _escaped({key: value for key, value in STORE.items() if key != "products"})
    hero, story = s["hero"], s["story"]
    free_shipping = f"Free shipping over {_rupees(FREE_SHIPPING)}"
    marquee = "\n".join(f"        <span>{item} ·</span>" for item in [free_shipping, *s["highlights"]] * 2)
    values = "\n".join(f"          <li>{item}</li>" for item in story["values"])
    facts = "\n".join(
        f'        <div class="stat"><dt>{item["label"]}</dt><dd>{item["value"]}</dd></div>' for item in story["facts"]
    )
    modern = release >= 2
    ring_pause = release >= 3
    sound = release >= 4

    hero_video_attrs = ' poster="assets/brand-poster.jpg" preload="metadata"' if modern else ""
    look_video_attrs = ' poster="assets/lookbook-poster.jpg" preload="metadata"' if modern else ""
    motion_toggle = (
        '      <button class="motion-toggle" id="motion-toggle" type="button" aria-pressed="false">Pause motion</button>\n'
        if modern
        else ""
    )
    account_label = ' aria-label="Open profile"' if modern else ""
    close_product = ' aria-label="Close quick view"' if modern else ""
    close_cart = ' aria-label="Close bag"' if modern else ""
    close_profile = ' aria-label="Close profile"' if modern else ""
    password_min = ' minlength="8"' if modern else ""
    note_live = ' role="status" aria-live="polite"' if modern else ""
    profile_intro = (
        "Create a profile to save your bag and wishlist on this device. "
        "Passwords are checked for length and never stored."
        if modern
        else "Create a profile to keep your bag and wishlist close at hand."
    )
    ring_toggle = (
        '        <button class="ring-toggle" id="ring-toggle" type="button" aria-pressed="false">Pause rotation</button>\n'
        if ring_pause
        else ""
    )
    sound_toggle = (
        '      <button class="icon-button" id="sound-toggle" type="button" aria-pressed="false" aria-label="Turn sound on" title="Turn sound on">\n'
        '        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M4 9.5h3.2L12 5.5v13l-4.8-4H4Z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M15.2 9.2a4 4 0 0 1 0 5.6M17.8 6.8a7.4 7.4 0 0 1 0 10.4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>\n'
        "      </button>\n"
        if sound
        else ""
    )
    sound_audio = (
        '  <audio id="ambient-sound" preload="none" loop aria-hidden="true">\n'
        '    <source src="assets/soundscape.m4a" type="audio/mp4">\n'
        "  </audio>\n"
        if sound
        else ""
    )

    chips = [
        '        <button class="filter-chip" type="button" data-filter="All" aria-pressed="true">All</button>'
    ]
    for category in CATEGORIES:
        chips.append(
            f'        <button class="filter-chip" type="button" data-filter="{category}" aria-pressed="false">{category}</button>'
        )
    filter_chips = "\n".join(chips)

    ring_cards = []
    for product_id in RING_IDS:
        product = product_by_id(product_id)
        ring_cards.append(
            f'          <button class="ring-card" type="button" data-product="{product["id"]}" aria-label="Quick view {product["name"]}">\n'
            f'            <img src="{product["image"]}" alt="" width="600" height="750">\n'
            f'            <span class="ring-name">{product["name"]}</span>\n'
            f'            <span class="ring-price">{_rupees(product["price"])}</span>\n'
            f"          </button>"
        )
    ring_cards_html = "\n".join(ring_cards)

    shots = []
    for index, product_id in enumerate(LOOKBOOK_IDS, 1):
        product = product_by_id(product_id)
        shots.append(
            f'        <li><button class="shot-button" type="button" data-product="{product["id"]}">'
            f'<span class="shot-no">{index:02d}</span> {product["name"]}</button></li>'
        )
    shots_html = "\n".join(shots)

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{s["name"]} — {s["tagline"]}</title>
  <meta name="description" content="{s["description"]}">
  <link rel="stylesheet" href="styles.css">
</head>
<body>
  <a class="skip-link" href="#main">Skip to content</a>

  <header class="site-header" id="site-header">
    <a class="brand" href="#top">{s["name"]}<span aria-hidden="true">.</span></a>
    <nav class="site-nav" id="site-nav" aria-label="Primary">
      <a href="#collection">Collection</a>
      <a href="#atelier">In 3D</a>
      <a href="#lookbook">Lookbook</a>
      <a href="#story">Our Story</a>
    </nav>
    <div class="header-actions">
{sound_toggle}      <button class="icon-button" id="account-open" type="button"{account_label} aria-haspopup="dialog">
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><circle cx="12" cy="8" r="3.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M4.5 20c.9-3.6 3.8-5.6 7.5-5.6s6.6 2 7.5 5.6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
      </button>
      <button class="icon-button" id="cart-open" type="button" aria-label="Open bag" aria-haspopup="dialog">
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><path d="M5.5 8h13l-1 11.5h-11Z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>
        <span class="cart-count" id="cart-count">0</span>
      </button>
      <button class="menu-toggle" id="menu-toggle" type="button" aria-controls="site-nav" aria-expanded="false">Menu</button>
    </div>
  </header>

  <main id="main">
    <section class="hero" id="top" aria-labelledby="hero-title">
      <video class="hero-video" id="hero-video" data-autoplay autoplay muted loop playsinline aria-hidden="true"{hero_video_attrs}>
        <source src="assets/brand-film.mp4" type="video/mp4">
      </video>
      <div class="hero-scrim" aria-hidden="true"></div>
      <div class="hero-content">
        <p class="eyebrow">{hero["eyebrow"]}</p>
        <h1 id="hero-title">{hero["titleLines"][0]}<br>{hero["titleLines"][1]}</h1>
        <p class="lede">{hero["text"]}</p>
        <div class="hero-actions">
          <a class="button button-primary" href="#collection">Shop the collection</a>
          <a class="button button-ghost" href="#atelier">See it in 3D</a>
        </div>
      </div>
{motion_toggle}      <p class="hero-caption">Campaign film · 8s loop</p>
    </section>

    <div class="marquee" aria-hidden="true">
      <div class="marquee-track">
{marquee}
      </div>
    </div>

    <section id="collection" class="collection" aria-labelledby="collection-title">
      <div class="section-head reveal" data-reveal>
        <p class="eyebrow">The Collection</p>
        <h2 id="collection-title">{s["collection"]["title"]}</h2>
        <p>{s["collection"]["text"]}</p>
      </div>
      <div class="filter-bar" role="group" aria-label="Filter products by category">
{filter_chips}
      </div>
      <p class="collection-status" id="collection-status" role="status" aria-live="polite">Loading the collection</p>
      <div class="product-grid" id="product-grid"></div>
    </section>

    <section id="atelier" class="atelier" aria-labelledby="atelier-title">
      <div class="section-head reveal" data-reveal>
        <p class="eyebrow">{s["name"]} in 3D</p>
        <h2 id="atelier-title">Turn the collection in your hands</h2>
        <p>Six signature products on a rotating stage. Drag to spin, use the arrow keys on the stage, hover to pause, or tap one for quick view.</p>
      </div>
      <div class="ring-stage" id="ring-stage" tabindex="0" role="group" aria-label="3D product carousel: drag or use left and right arrow keys to rotate">
        <div class="ring" id="ring">
{ring_cards_html}
        </div>
      </div>
      <div class="ring-controls">
        <button class="icon-button ring-arrow" id="ring-prev" type="button" aria-label="Rotate carousel left">←</button>
        <p class="ring-hint">Drag · <kbd>←</kbd> <kbd>→</kbd> · hover to pause</p>
        <button class="icon-button ring-arrow" id="ring-next" type="button" aria-label="Rotate carousel right">→</button>
      </div>
      <div class="ring-foot">
{ring_toggle}        <p class="muted">The carousel pauses on hover, while dragging, and for visitors who prefer reduced motion.</p>
      </div>
    </section>

    <section id="lookbook" class="lookbook" aria-labelledby="lookbook-title">
      <div class="lookbook-copy reveal" data-reveal>
        <p class="eyebrow">The Lookbook</p>
        <h2 id="lookbook-title">One reel.<br>Five picks.<br>Shop the frame.</h2>
        <p>Tap a pick to open it in quick view and add it to your bag.</p>
      </div>
      <div class="lookbook-media reveal" data-reveal>
        <video class="lookbook-video" id="lookbook-video" data-autoplay autoplay muted loop playsinline aria-hidden="true"{look_video_attrs}>
          <source src="assets/lookbook-reel.mp4" type="video/mp4">
        </video>
        <p class="lookbook-tag">Lookbook reel · 6s loop</p>
      </div>
      <ul class="lookbook-shots" aria-label="Looks in the reel">
{shots_html}
      </ul>
    </section>

    <section id="story" class="story" aria-labelledby="story-title">
      <div class="story-copy reveal" data-reveal>
        <p class="eyebrow">Our Story</p>
        <h2 id="story-title">{story["title"]}</h2>
        <p>{story["text"]}</p>
        <ul class="values">
{values}
        </ul>
      </div>
      <dl class="stats reveal" data-reveal>
{facts}
      </dl>
    </section>

    <section id="newsletter" class="newsletter" aria-labelledby="newsletter-title">
      <p class="eyebrow">The List</p>
      <h2 id="newsletter-title">First dibs on new drops</h2>
      <p>One email a month. New arrivals, restocks, nothing else.</p>
      <form class="signup" id="newsletter-form" novalidate>
        <label for="newsletter-email">Email address</label>
        <div class="signup-row">
          <input id="newsletter-email" name="email" type="email" placeholder="you@example.com" autocomplete="email" required>
          <button class="button button-primary" type="submit">Join the list</button>
        </div>
      </form>
      <p class="form-note" id="newsletter-note" role="status" aria-live="polite"></p>
    </section>
  </main>

  <footer class="site-footer">
    <div>
      <p class="footer-brand">{s["name"]}</p>
      <p>{s["description"]}</p>
    </div>
    <p>© 2026 {s["name"]}. {s["tagline"]}.</p>
  </footer>

  <dialog class="product-dialog" id="product-dialog" aria-labelledby="product-dialog-title">
    <div class="drawer-head">
      <h2 id="product-dialog-title">Quick view</h2>
      <button class="icon-button close-button" id="product-close" type="button"{close_product}>×</button>
    </div>
    <div class="product-detail" id="product-detail">
      <p class="muted">Choose something from the collection to preview it here.</p>
    </div>
  </dialog>

  <dialog class="drawer cart-dialog" id="cart-dialog" aria-labelledby="cart-title">
    <div class="drawer-head">
      <h2 id="cart-title">Your bag</h2>
      <button class="icon-button close-button" id="cart-close" type="button"{close_cart}>×</button>
    </div>
    <div class="ship">
      <p class="ship-note" id="ship-note" role="status" aria-live="polite">Free shipping on orders over {_rupees(FREE_SHIPPING)}.</p>
      <div class="ship-track" aria-hidden="true"><span class="ship-bar" id="ship-bar"></span></div>
    </div>
    <ul class="cart-items" id="cart-items"></ul>
    <p class="cart-empty" id="cart-empty">Your bag is empty — add something you like.</p>
    <div class="cart-foot">
      <p class="cart-total"><span>Subtotal</span> <strong id="cart-subtotal">₹0</strong></p>
      <p class="cart-note" id="cart-note" role="status" aria-live="polite"></p>
      <button class="button button-primary" id="cart-checkout" type="button">Checkout</button>
    </div>
  </dialog>

  <dialog class="drawer profile-dialog" id="profile-dialog" aria-labelledby="profile-title">
    <div class="drawer-head">
      <h2 id="profile-title">Your {s["name"]} profile</h2>
      <button class="icon-button close-button" id="profile-close" type="button"{close_profile}>×</button>
    </div>
    <div id="profile-form-wrap">
      <p class="muted">{profile_intro}</p>
      <form class="profile-form" id="profile-form" novalidate>
        <label for="profile-name">Name</label>
        <input id="profile-name" name="name" type="text" autocomplete="name" required>
        <label for="profile-email">Email</label>
        <input id="profile-email" name="email" type="email" autocomplete="email" required>
        <label for="profile-password">Password</label>
        <input id="profile-password" name="password" type="password" autocomplete="new-password"{password_min} required>
        <p class="profile-note" id="profile-note"{note_live}></p>
        <button class="button button-primary" type="submit">Create profile</button>
      </form>
    </div>
    <div class="profile-view" id="profile-view" hidden>
      <div class="profile-card">
        <p class="profile-avatar" id="profile-avatar" aria-hidden="true"></p>
        <div>
          <h3 id="profile-name-view"></h3>
          <p id="profile-email-view"></p>
          <p class="muted">Member since <span id="profile-since"></span></p>
          <p class="muted"><span id="profile-bag-count">0</span> in bag · <span id="profile-wish-count">0</span> saved</p>
        </div>
      </div>
      <button class="button button-ghost" id="profile-signout" type="button">Sign out</button>
    </div>
  </dialog>

{sound_audio}  <script src="products.js"></script>
  <script src="script.js"></script>
</body>
</html>
"""
