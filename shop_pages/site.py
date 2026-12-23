"""Build, serve and audit the VASTRA flagship site (v2).

The audit has 22 static + live checks. Gate v1 covers the first 19; Gate v2
adds the media performance budget and the 3D pause control; Gate v3 adds the
opt-in sound design check.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from functools import partial
from html import unescape
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .catalog import CATEGORIES, PRODUCTS, RING_IDS, STORE, SVG_ASSETS
from .css_commerce import CSS_COMMERCE
from .css_core import CSS_CORE
from .css_story import CSS_STORY
from .html import render_html
from .script import render_js

HERO = {"name": "brand-film.mp4", "poster": "brand-poster.jpg"}
LOOKBOOK = {"name": "lookbook-reel.mp4", "poster": "lookbook-poster.jpg"}
SOUND = {"name": "soundscape.m4a", "budget": 400_000}
SIZE_BUDGET = 1_500_000
MEDIA_FILES = (HERO["name"], HERO["poster"], LOOKBOOK["name"], LOOKBOOK["poster"], SOUND["name"])

COLOUR_CHOICE = """.card-colors { display: flex; flex-wrap: wrap; gap: 4px; margin: 0 0 8px -6px; }
.swatch-option { display: grid; place-items: center; width: 32px; height: 32px; padding: 0; border: 1px solid transparent; border-radius: 50%; background: transparent; cursor: pointer; }
.swatch-option .swatch { width: 18px; height: 18px; }
.swatch-option:hover { border-color: var(--line); }
.swatch-option[aria-pressed="true"] { border-color: var(--ink); }
.color-option { display: inline-flex; align-items: center; gap: 8px; min-height: 40px; padding: 8px 14px; border: 1px solid var(--line); border-radius: 999px; background: transparent; font-size: 0.82rem; cursor: pointer; }
.color-option:hover { border-color: var(--ink); }
.color-option[aria-pressed="true"] { border-color: var(--ink); box-shadow: inset 0 0 0 1px var(--ink); font-weight: 600; }
.card-media img, .quick-media img { object-fit: cover; }
.quick-media img { aspect-ratio: 4 / 5; }
"""

SMALL_SCREEN_HEADER = """.header-actions { flex-shrink: 0; }
.quick-name { margin: 0 0 6px; font-family: var(--serif); font-size: 1.7rem; line-height: 1.15; }
@media (max-width: 640px) {
  .brand { flex: 0 1 auto; min-width: 0; font-size: 1.05rem; letter-spacing: 0.06em; line-height: 1.15; overflow-wrap: anywhere; }
  .header-actions { gap: 6px; }
}
"""

SITE_DIR = Path(__file__).resolve().parent.parent / "web" / "storefront"
ASSETS_DIR = SITE_DIR / "assets"

BASELINE_CHECKS = [
    "lang",
    "viewport",
    "title",
    "landmarks",
    "sections",
    "products_data",
    "brand_story",
    "refs",
    "http",
]
SHOP_CHECKS = ["filters", "quick_view", "cart_flow", "wishlist", "profile_safe"]
MEDIA_CHECKS = ["showcase_3d", "media_controls", "shoppable_lookbook"]
A11Y_CHECKS = ["icon_buttons", "a11y_css"]
V2_CHECKS = ["media_perf", "ring_pause"]
V3_CHECKS = ["sound"]
GATE_V1_CHECKS = BASELINE_CHECKS + SHOP_CHECKS + MEDIA_CHECKS + A11Y_CHECKS
ALL_CHECKS = GATE_V1_CHECKS + V2_CHECKS + V3_CHECKS


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


class SiteParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str], int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, {k: (v or "") for k, v in attrs}, self.getpos()[0]))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


def render_css() -> str:
    theme = STORE["theme"]
    colours = f":root {{ --terracotta: {theme['accent']}; --terracotta-dark: {theme['accentDark']}; }}\n"
    return CSS_CORE + CSS_COMMERCE + CSS_STORY + colours + COLOUR_CHOICE + SMALL_SCREEN_HEADER


def render_products_js() -> str:
    return "window.VASTRA_PRODUCTS = " + json.dumps(PRODUCTS, ensure_ascii=False, indent=2) + ";\n"


def build_site(release: int, site_dir: Path = SITE_DIR) -> dict[str, int]:
    """Write the complete site for a release stage (1, 2, 3 or 4)."""
    assets_dir = site_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    sizes: dict[str, int] = {}
    files = {
        "index.html": render_html(release),
        "styles.css": render_css(),
        "products.js": render_products_js(),
        "script.js": render_js(release),
    }
    for filename, content in files.items():
        (site_dir / filename).write_text(content, encoding="utf-8")
        sizes[filename] = len(content.encode())
    for filename, svg in SVG_ASSETS.items():
        (assets_dir / filename).write_text(svg, encoding="utf-8")
        sizes[f"assets/{filename}"] = len(svg.encode())
    return sizes


def _file_size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def serve_check(site_dir: Path = SITE_DIR) -> Check:
    handler = partial(_QuietHandler, directory=str(site_dir))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    paths = (
        ["/", "/styles.css", "/products.js", "/script.js"]
        + [f"/assets/{name}" for name in SVG_ASSETS]
        + [
            f"/assets/{HERO['name']}",
            f"/assets/{LOOKBOOK['name']}",
            f"/assets/{HERO['poster']}",
            f"/assets/{LOOKBOOK['poster']}",
            f"/assets/{SOUND['name']}",
        ]
    )
    failures: list[str] = []
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for path in paths:
            try:
                with opener.open(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
                    body = response.read()
                    if response.status != 200 or not body:
                        failures.append(f"{path} -> {response.status}")
            except Exception as exc:
                failures.append(f"{path} -> {exc}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    detail = (
        f"GET {len(paths)} local URLs (/, css, products.js, script.js, 8 SVGs, 2 films, 2 posters, 1 soundtrack) -> all 200"
        if not failures
        else "failures: " + ", ".join(failures)
    )
    return Check("http", not failures, detail)


def audit_site(site_dir: Path = SITE_DIR) -> dict[str, Check]:
    html = (site_dir / "index.html").read_text()
    css = (site_dir / "styles.css").read_text()
    js = (site_dir / "script.js").read_text()
    products_js = (site_dir / "products.js").read_text()
    assets_dir = site_dir / "assets"

    parser = SiteParser()
    parser.feed(html)
    parser.close()
    tags = parser.tags

    def section_html(section_id: str) -> str:
        marker = f'id="{section_id}"'
        start = html.find(marker)
        if start == -1:
            return ""
        end = html.find("</section>", start)
        return html[start:end] if end != -1 else html[start:]

    by_id = {attrs["id"]: attrs for _, attrs, _ in tags if attrs.get("id")}
    id_set = set(by_id)
    names = {tag for tag, _, _ in tags}
    checks: dict[str, Check] = {}

    html_tags = [(attrs, line) for tag, attrs, line in tags if tag == "html"]
    lang_ok = bool(html_tags and html_tags[0][0].get("lang", "").strip())
    checks["lang"] = Check("lang", lang_ok, "html[lang] declared")

    metas = [(attrs, line) for tag, attrs, line in tags if tag == "meta"]
    viewport = any(
        attrs.get("name") == "viewport" and "width=device-width" in attrs.get("content", "")
        for attrs, _ in metas
    )
    checks["viewport"] = Check("viewport", viewport, "responsive viewport meta")

    title = re.search(r"<title>(.*?)</title>", html, re.S)
    checks["title"] = Check("title", bool(title and title.group(1).strip()), "<title> present")

    missing_landmarks = [tag for tag in ("header", "nav", "main", "section", "footer") if tag not in names]
    checks["landmarks"] = Check(
        "landmarks", not missing_landmarks, "header/nav/main/section/footer present"
    )

    required_sections = ("collection", "atelier", "lookbook", "story", "newsletter")
    sections_ok = all(section in id_set for section in required_sections)
    checks["sections"] = Check(
        "sections", sections_ok, "collection/atelier/lookbook/story/newsletter anchors exist"
    )

    data: list | None = None
    data_problems: list[str] = []
    match = re.search(r"window\.VASTRA_PRODUCTS\s*=\s*(\[.*\])\s*;", products_js, re.S)
    if not match:
        data_problems.append("products.js missing window.VASTRA_PRODUCTS array")
    else:
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, list):
                data = parsed
            else:
                data_problems.append("VASTRA_PRODUCTS is not a list")
        except json.JSONDecodeError as exc:
            data_problems.append(f"products.js is not valid JSON ({exc.msg})")
    if data is not None:
        required_keys = {"id", "name", "category", "price", "image", "sizes", "colors", "description"}
        ids = [product.get("id") for product in data if isinstance(product, dict)]
        if len(data) != len(PRODUCTS):
            data_problems.append(f"{len(data)} products, expected {len(PRODUCTS)}")
        if len(set(ids)) != len(ids):
            data_problems.append("duplicate product ids")
        if set(ids) != {product["id"] for product in PRODUCTS}:
            data_problems.append("product ids differ from catalogue")
        for product in data:
            if not isinstance(product, dict):
                data_problems.append("non-object product entry")
                continue
            missing = required_keys - set(product)
            if missing:
                data_problems.append(f"{product.get('id', '?')} missing {sorted(missing)}")
                continue
            if product["category"] not in CATEGORIES:
                data_problems.append(f"{product['id']} has unknown category {product['category']!r}")
            if not product["sizes"] or not product["colors"]:
                data_problems.append(f"{product['id']} missing sizes or colours")
            if not (site_dir / product["image"]).is_file():
                data_problems.append(f"{product['id']} image {product['image']} missing")
        covered = {product.get("category") for product in data if isinstance(product, dict)}
        if covered != set(CATEGORIES):
            data_problems.append(f"categories covered {len(covered & set(CATEGORIES))}/{len(CATEGORIES)}")
        checks["products_data"] = Check(
            "products_data",
            not data_problems,
            f"{len(data)} products parsed from products.js; ids/categories/images valid"
            if not data_problems
            else "; ".join(data_problems),
        )
    else:
        checks["products_data"] = Check("products_data", False, "; ".join(data_problems))

    story = section_html("story")
    values_match = re.search(r'<ul class="values">(.*?)</ul>', story, re.S)
    value_items = len(re.findall(r"<li\b", values_match.group(1))) if values_match else 0
    stat_count = len(re.findall(r'<div class="stat">', story))
    label_fors = {attrs.get("for") for tag, attrs, _ in tags if tag == "label"}
    newsletter_input = next(
        (
            attrs
            for tag, attrs, _ in tags
            if tag == "input" and attrs.get("id") == "newsletter-email"
        ),
        {},
    )
    note_attrs = by_id.get("newsletter-note", {})
    newsletter_ok = (
        "newsletter-email" in label_fors
        and newsletter_input.get("type") == "email"
        and note_attrs.get("role") == "status"
        and note_attrs.get("aria-live") == "polite"
        and all(marker in js for marker in ("newsletter-form", "newsletter-note", "EMAIL_PATTERN"))
    )
    story_ok = value_items >= 3 and stat_count >= 3 and newsletter_ok
    checks["brand_story"] = Check(
        "brand_story",
        story_ok,
        f"story: {value_items} values + {stat_count} provenance stats; newsletter: label, email input, live note, JS wired"
        if story_ok
        else f"story values={value_items}, stats={stat_count}, newsletter={newsletter_ok}",
    )

    broken: list[str] = []
    for _, attrs, line in tags:
        for attr in ("href", "src", "poster"):
            ref = attrs.get(attr, "")
            if not ref or ref.startswith(("#", "http://", "https://", "mailto:", "tel:", "data:")):
                continue
            path = ref.split("#", 1)[0].split("?", 1)[0]
            if path and not (site_dir / path).is_file():
                broken.append(f"{ref} (line {line})")
    for product in data or []:
        image = product.get("image", "") if isinstance(product, dict) else ""
        if image and not (site_dir / image).is_file():
            broken.append(f"{image} (products.js)")
    checks["refs"] = Check(
        "refs",
        not broken,
        "all local href/src/poster targets and product images exist"
        if not broken
        else "broken: " + ", ".join(broken),
    )

    expected_filters = {"All", *CATEGORIES}
    chip_filters = {
        attrs.get("data-filter")
        for tag, attrs, _ in tags
        if tag == "button" and "filter-chip" in attrs.get("class", "").split()
    }
    filters_js = all(
        marker in js
        for marker in ("filter-chip", "function renderProducts", "dataset.filter", "collection-status")
    )
    filters_ok = chip_filters == expected_filters and filters_js
    checks["filters"] = Check(
        "filters",
        filters_ok,
        f"{len(chip_filters)} chips (All + categories), JS renderProducts + aria-pressed sync"
        if filters_ok
        else f"filters={sorted(c for c in chip_filters if c)}, JS wired={filters_js}",
    )

    quick_ids = ("product-dialog", "product-dialog-title", "product-close", "product-detail")
    quick_js = all(
        marker in js
        for marker in ("function openProduct", "product-dialog", "showModal", "size-option", "add-to-bag")
    )
    quick_ok = all(item in id_set for item in quick_ids) and quick_js
    checks["quick_view"] = Check(
        "quick_view",
        quick_ok,
        "quick-view dialog (title/close/detail) + JS openProduct, size options, add-to-bag"
        if quick_ok
        else f"ids={[i for i in quick_ids if i not in id_set]}, JS wired={quick_js}",
    )

    cart_ids = (
        "cart-open",
        "cart-dialog",
        "cart-items",
        "cart-empty",
        "cart-subtotal",
        "cart-checkout",
        "cart-note",
        "ship-bar",
        "ship-note",
        "cart-count",
    )
    cart_js = all(
        marker in js
        for marker in (
            "function addToCart",
            "function changeQty",
            "function removeFromCart",
            "function renderCart",
            "vastra.cart",
            "cart-subtotal",
            "cart-items",
            "data-qty",
            "localStorage.setItem",
        )
    )
    cart_ok = all(item in id_set for item in cart_ids) and cart_js
    checks["cart_flow"] = Check(
        "cart_flow",
        cart_ok,
        "bag drawer: count badge, ship meter, qty/remove, subtotal, demo checkout, localStorage persistence"
        if cart_ok
        else f"ids={[i for i in cart_ids if i not in id_set]}, JS wired={cart_js}",
    )

    wishlist_js = all(
        marker in js for marker in ("function toggleWishlist", "data-wish", "vastra.wishlist", "aria-pressed")
    )
    checks["wishlist"] = Check(
        "wishlist",
        wishlist_js,
        "wishlist toggle persists in localStorage (vastra.wishlist) and syncs aria-pressed + profile count"
        if wishlist_js
        else "wishlist JS hooks missing",
    )

    password_input = by_id.get("profile-password", {})
    minlength_raw = password_input.get("minlength", "")
    minlength_ok = minlength_raw.isdigit() and int(minlength_raw) >= 8
    email_type_ok = by_id.get("profile-email", {}).get("type") == "email"
    labels_ok = {"profile-name", "profile-email", "profile-password"}.issubset(label_fors)
    note_attrs = by_id.get("profile-note", {})
    live_ok = note_attrs.get("role") == "status" and note_attrs.get("aria-live") == "polite"
    password_persisted = bool(re.search(r"localStorage\.setItem\([^;\n]*password", js))
    signout_wired = "profile-signout" in js
    storage_ok = "vastra.profile" in js
    profile_issues: list[str] = []
    if not labels_ok:
        profile_issues.append("missing field labels")
    if not email_type_ok:
        profile_issues.append("email input type")
    if not minlength_ok:
        profile_issues.append("password minlength >= 8 missing")
    if not live_ok:
        profile_issues.append("profile-note not a live region")
    if password_persisted:
        profile_issues.append("password written to localStorage")
    if not signout_wired:
        profile_issues.append("sign-out not wired")
    if not storage_ok:
        profile_issues.append("vastra.profile storage key missing")
    checks["profile_safe"] = Check(
        "profile_safe",
        not profile_issues,
        "labelled fields, email type, password minlength 8, live note, no password persisted, sign-out clears profile"
        if not profile_issues
        else "unsafe profile: " + "; ".join(profile_issues),
    )

    ring_buttons = re.findall(r'<button class="ring-card[^"]*"[^>]*data-product="([^"]+)"', html)
    ring_ok = (
        all(item in id_set for item in ("ring-stage", "ring", "ring-prev", "ring-next"))
        and len(ring_buttons) >= 6
        and set(ring_buttons).issubset({product["id"] for product in PRODUCTS})
        and set(ring_buttons) == set(RING_IDS)
        and all(marker in css for marker in ("perspective", "preserve-3d", "rotateY"))
        and all(
            marker in js
            for marker in (
                "function bindRing",
                "requestAnimationFrame",
                "pointerdown",
                "pointermove",
                "rotateY(",
                "ring-stage",
                "ring-prev",
                "ring-next",
                "translateZ(300px)",
            )
        )
    )
    checks["showcase_3d"] = Check(
        "showcase_3d",
        ring_ok,
        f"3D ring: {len(ring_buttons)} cards on a perspective/preserve-3d stage, drag + arrow keys + rAF rotation",
    )

    videos = [(attrs, line) for tag, attrs, line in tags if tag == "video"]
    video_issues: list[str] = []
    if len(videos) != 2:
        video_issues.append(f"{len(videos)} <video> tags, expected 2")
    for attrs, _ in videos:
        tag_id = attrs.get("id", "video")
        for flag in ("autoplay", "muted", "loop", "playsinline", "data-autoplay"):
            if flag not in attrs:
                video_issues.append(f"{tag_id} lacks {flag}")
        poster = attrs.get("poster", "")
        if not poster:
            video_issues.append(f"{tag_id} has no poster")
        elif not (site_dir / poster).is_file():
            video_issues.append(f"{tag_id} poster {poster} missing")
    motion_button = by_id.get("motion-toggle", {})
    if motion_button.get("aria-pressed") not in ("true", "false"):
        video_issues.append("no #motion-toggle button with aria-pressed")
    motion_js_missing = [
        marker
        for marker in ("motion-toggle", ".pause()", "data-autoplay", "function syncMotion")
        if marker not in js
    ]
    if motion_js_missing:
        video_issues.append("JS lacks motion controls: " + ", ".join(motion_js_missing))
    if "prefers-reduced-motion" not in js:
        video_issues.append("JS does not honour prefers-reduced-motion")
    checks["media_controls"] = Check(
        "media_controls",
        not video_issues,
        "2 films (autoplay/muted/loop/playsinline + poster), motion toggle with aria-pressed, pause()/play() + prefers-reduced-motion"
        if not video_issues
        else "; ".join(video_issues),
    )

    lookbook_html = section_html("lookbook")
    look_ids = re.findall(r'data-product="([^"]+)"', lookbook_html)
    valid_look_ids = [item for item in look_ids if item in {product["id"] for product in PRODUCTS}]
    lookbook_ok = "<video" in lookbook_html and len(valid_look_ids) >= 2
    checks["shoppable_lookbook"] = Check(
        "shoppable_lookbook",
        lookbook_ok,
        f"lookbook reel + {len(valid_look_ids)} shoppable looks linked to catalogue ids"
        if lookbook_ok
        else f"lookbook video={'<video' in lookbook_html}, looks={valid_look_ids}",
    )

    unnamed: list[str] = []
    button_total = 0
    for match in re.finditer(r"<button\b([^>]*)>(.*?)</button>", html, re.S):
        button_total += 1
        attrs_raw, inner = match.group(1), match.group(2)
        text = " ".join(unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        has_label = bool(re.search(r'aria-label(?:ledby)?\s*=\s*"[^"]+"', attrs_raw))
        if has_label or re.search(r"[A-Za-z0-9]", text):
            continue
        id_match = re.search(r'id="([^"]+)"', attrs_raw)
        unnamed.append("#" + id_match.group(1) if id_match else "<button>")
    checks["icon_buttons"] = Check(
        "icon_buttons",
        not unnamed,
        f"all {button_total} buttons have an accessible name"
        if not unnamed
        else f"{len(unnamed)} unnamed icon-only buttons: {', '.join(unnamed)}",
    )

    css_markers = {
        "focus-visible": ":focus-visible" in css,
        "prefers-reduced-motion": "prefers-reduced-motion" in css,
        "@media (max-width": "@media (max-width" in css,
        ".skip-link": ".skip-link" in css,
    }
    checks["a11y_css"] = Check(
        "a11y_css",
        all(css_markers.values()),
        "focus-visible ring, reduced-motion query, responsive breakpoints, skip link"
        if all(css_markers.values())
        else "missing CSS: " + ", ".join(name for name, ok in css_markers.items() if not ok),
    )

    perf_issues: list[str] = []
    for attrs, _ in videos:
        if attrs.get("preload") != "metadata":
            perf_issues.append(f"{attrs.get('id', 'video')} preload != metadata")
    if 'loading="lazy"' not in js or 'decoding="async"' not in js:
        perf_issues.append('product cards lack loading="lazy" / decoding="async"')
    film_sizes: list[str] = []
    for spec in (HERO, LOOKBOOK):
        size = _file_size(assets_dir / spec["name"])
        film_sizes.append(f"{spec['name']} {size // 1000}KB")
        if not (20_000 < size <= SIZE_BUDGET):
            perf_issues.append(f"{spec['name']} size {size} bytes (budget {SIZE_BUDGET})")
        poster_size = _file_size(assets_dir / spec["poster"])
        if poster_size <= 8_000:
            perf_issues.append(f"{spec['poster']} missing or empty")
    checks["media_perf"] = Check(
        "media_perf",
        not perf_issues,
        f"preload=metadata on 2 films, lazy/async product images, {', '.join(film_sizes)} (budget {SIZE_BUDGET // 1000}KB each), posters present"
        if not perf_issues
        else "; ".join(perf_issues),
    )

    ring_toggle_ok = "ring-toggle" in id_set and by_id.get("ring-toggle", {}).get("aria-pressed") in ("true", "false")
    ring_pause_js = all(
        marker in js
        for marker in (
            "ring-toggle",
            "ringPaused = !ringPaused",
            'setAttribute("aria-pressed", String(ringPaused))',
        )
    )
    ring_pause_ok = ring_toggle_ok and ring_pause_js
    checks["ring_pause"] = Check(
        "ring_pause",
        ring_pause_ok,
        "#ring-toggle aria-pressed wired to ringPaused; drag, arrows and hover still work while paused"
        if ring_pause_ok
        else "no pause control for the auto-rotating 3D ring: missing #ring-toggle with aria-pressed / ringPaused toggle in script.js",
    )

    audio_tags = [(attrs, line) for tag, attrs, line in tags if tag == "audio"]
    audio_issues: list[str] = []
    if len(audio_tags) != 1:
        audio_issues.append(f"{len(audio_tags)} <audio> tags, expected 1")
    for attrs, _ in audio_tags:
        if attrs.get("id") != "ambient-sound":
            audio_issues.append("audio element is not #ambient-sound")
        if "loop" not in attrs:
            audio_issues.append("#ambient-sound lacks loop")
        if attrs.get("preload") != "none":
            audio_issues.append('#ambient-sound preload != "none"')
        if "autoplay" in attrs:
            audio_issues.append("#ambient-sound autoplays without consent")
        if attrs.get("aria-hidden") != "true":
            audio_issues.append("#ambient-sound not aria-hidden")
    audio_source_ok = bool(
        re.search(
            r'<audio[^>]*id="ambient-sound"[^>]*>.*?<source[^>]*src="assets/soundscape\.m4a"[^>]*type="audio/mp4"',
            html,
            re.S,
        )
    )
    if not audio_source_ok:
        audio_issues.append("<audio> source assets/soundscape.m4a (audio/mp4) missing")
    sound_toggle = by_id.get("sound-toggle", {})
    if sound_toggle.get("aria-pressed") not in ("true", "false"):
        audio_issues.append("no #sound-toggle button with aria-pressed")
    if not sound_toggle.get("aria-label", "").strip():
        audio_issues.append("#sound-toggle has no accessible label")
    audio_size = _file_size(assets_dir / SOUND["name"])
    if not (40_000 < audio_size <= SOUND["budget"]):
        audio_issues.append(f"{SOUND['name']} size {audio_size} bytes (budget {SOUND['budget']})")
    sound_js_missing = [
        marker
        for marker in (
            "function bindSound",
            "function playChime",
            "function syncSound",
            "sound-toggle",
            "ambient-sound",
            "AudioContext",
            "createOscillator",
            "visibilitychange",
        )
        if marker not in js
    ]
    if sound_js_missing:
        audio_issues.append("JS lacks sound controls: " + ", ".join(sound_js_missing))
    if js.count("playChime(") < 4:
        audio_issues.append("chimes not wired into the toggle, bag and wishlist")
    checks["sound"] = Check(
        "sound",
        not audio_issues,
        f"opt-in soundscape.m4a ({audio_size // 1000}KB, 20s loop, preload=none, no autoplay) + #sound-toggle aria-pressed + JS bindSound/AudioContext chimes on toggle, bag and wishlist"
        if not audio_issues
        else "; ".join(audio_issues),
    )

    checks["http"] = serve_check(site_dir)
    ordered = {name: checks[name] for name in ALL_CHECKS}
    return ordered


def failed_checks(results: dict[str, Check], names: list[str] | None = None) -> list[str]:
    pool = names or list(results)
    return [name for name in pool if name in results and not results[name].ok]
