"""Storefront gate for the store: the flagship site wired to live stock, checkout and the owner console.

Verifier-UI runs this audit. The 22 base checks come from the released shop_pages
flagship audit; the live checks probe the running server for /api/products,
the real /api/orders checkout and the /admin/ entry point. checkout_retry_safe
is added in Gate v2 after the Tester's finding F-03.
"""

from __future__ import annotations

import re
import uuid
from html import escape
from pathlib import Path

from shop_pages import ALL_CHECKS as BASE_CHECKS, audit_site
from shop_pages.catalog import STORE_NAME
from shop_pages.site import Check

from .client import ApiClient
from .config import SITE_DIR
from .gates import MustHave, evaluate_gate, gate_check_names

UI_LIVE_V1_CHECKS = ("live_stock", "live_checkout", "admin_entry")
UI_V2_CHECKS = ("checkout_retry_safe",)
UI_ALL_CHECKS = tuple(BASE_CHECKS) + UI_LIVE_V1_CHECKS + UI_V2_CHECKS

UI_MUST_HAVES_V1 = (
    MustHave("UMH-01", "Flagship catalogue & product content", ("products_data", "refs", "sections", "landmarks", "title", "lang", "viewport")),
    MustHave("UMH-02", "Discovery, quick view & bag flow", ("filters", "quick_view", "cart_flow", "wishlist")),
    MustHave("UMH-03", "Motion, media & sound controls", ("media_controls", "shoppable_lookbook", "showcase_3d", "media_perf", "ring_pause", "sound")),
    MustHave("UMH-04", "Accessible, private customer experience", ("icon_buttons", "a11y_css", "profile_safe", "brand_story"), "blocker"),
    MustHave("UMH-05", "Served baseline assets", ("http",)),
    MustHave("UMH-06", "Live stock on the storefront", ("live_stock",)),
    MustHave("UMH-07", "Real checkout creates an invoice", ("live_checkout",), "blocker"),
    MustHave("UMH-08", "Owner dashboard entry", ("admin_entry",)),
)
UI_MUST_HAVES_V2 = UI_MUST_HAVES_V1 + (
    MustHave("UMH-09", "Retry-safe checkout", ("checkout_retry_safe",), "blocker"),
)

LIVE_STOCK_MARKERS = (
    '"/api/products"',
    "window.VASTRA_PRODUCTS",
    "product.stock = live.stock",
    ".live-stock",
    '"Sold out"',
    "data-add",
    "disabled",
    ".quick-stock",
    "filter-chip",
    "ring-card[data-product]",
    'getAttribute("data-view")',
)
LIVE_CHECKOUT_MARKERS = (
    "/api/orders",
    "idempotency_key",
    "vastra.cart",
    "data-remove",
    "#cart-note",
    "cloneNode(true)",
    "invoice.number",
)
ADMIN_ENTRY_JS_MARKERS = (
    "#owner-dashboard-link",
    'setAttribute("href", "/admin/")',
    "link.hidden = false",
)
RETRY_SAFE_MARKERS = (
    "LIVE.order.inFlight",
    'setAttribute("aria-busy", "true")',
    "button.disabled = Boolean(busy)",
    "function cartSignature",
    "LIVE.order.signature !== signature",
    "var key = currentKey(signature)",
)


def ui_must_haves(version: int) -> tuple[MustHave, ...]:
    if version == 1:
        return UI_MUST_HAVES_V1
    if version == 2:
        return UI_MUST_HAVES_V2
    raise ValueError(f"unknown Storefront Gate version: {version}")


def evaluate_ui_gate(version: int, results: dict) -> "object":
    return evaluate_gate(ui_must_haves(version), results, gate_key="ui", version=version)


def ui_check_names(version: int) -> list[str]:
    return gate_check_names(ui_must_haves(version))


def audit_ui(site_dir: Path | str = SITE_DIR, base_url_or_client: str | ApiClient = "http://127.0.0.1:8030") -> dict[str, Check]:
    site_dir = Path(site_dir)
    client = base_url_or_client if isinstance(base_url_or_client, ApiClient) else ApiClient(str(base_url_or_client))
    results: dict[str, Check] = dict(audit_site(site_dir))
    index_html = (site_dir / "index.html").read_text()
    live_js_path = site_dir / "live.js"
    live_css_path = site_dir / "live.css"
    live_js = live_js_path.read_text() if live_js_path.is_file() else ""
    live_css = live_css_path.read_text() if live_css_path.is_file() else ""

    # -- live_stock ---------------------------------------------------------
    issues: list[str] = []
    if not live_js:
        issues.append("live.js was not built")
    missing = [marker for marker in LIVE_STOCK_MARKERS if marker not in live_js]
    if missing:
        issues.append("live.js lacks wiring: " + ", ".join(missing))
    if 'href="live.css"' not in index_html or 'src="live.js"' not in index_html:
        issues.append("index.html does not load live.css and live.js")
    try:
        status, headers, _ = client.request("GET", "/live.js")
        if status != 200 or "javascript" not in headers.get("content-type", ""):
            issues.append(f"GET /live.js -> {status}")
        status, headers, _ = client.request("GET", "/live.css")
        if status != 200 or "css" not in headers.get("content-type", ""):
            issues.append(f"GET /live.css -> {status}")
        status, payload = client.get("/api/products", token=None)
        products = payload.get("products") if isinstance(payload, dict) else None
        if status != 200 or not isinstance(products, list) or len(products) < 8:
            issues.append(f"GET /api/products -> {status} with {len(products) if isinstance(products, list) else 'no'} products")
        else:
            bad = [
                str(product.get("id")) for product in products
                if not isinstance(product.get("stock"), int) or not isinstance(product.get("low_stock"), int)
                or not isinstance(product.get("price_paise"), int)
            ]
            if bad:
                issues.append("products missing integer stock/low_stock/price_paise: " + ", ".join(bad))
    except ConnectionError as error:
        issues.append(str(error))
    results["live_stock"] = Check(
        "live_stock",
        not issues,
        "live.js loads /api/products and merges stock into window.VASTRA_PRODUCTS; cards show In stock · Only N left · Sold out, Add to bag disabled when out, quick view gets .quick-stock and chips re-decorate"
        if not issues
        else "; ".join(issues),
    )

    # -- live_checkout ------------------------------------------------------
    issues = []
    if not live_js:
        issues.append("live.js was not built")
    missing = [marker for marker in LIVE_CHECKOUT_MARKERS if marker not in live_js]
    if missing:
        issues.append("live.js lacks checkout wiring: " + ", ".join(missing))
    order_detail = []
    try:
        status, payload = client.get("/api/products", token=None)
        products = payload.get("products", []) if isinstance(payload, dict) else []
        candidates = [product for product in products if isinstance(product.get("stock"), int) and product["stock"] > 0]
        if not candidates:
            issues.append("no in-stock product available to probe checkout")
        else:
            product = max(candidates, key=lambda item: item["stock"])
            size = product["sizes"][0] if product.get("sizes") else ""
            before = product["stock"]
            key = "ui-gate-" + uuid.uuid4().hex[:12]
            status, payload = client.post(
                "/api/orders",
                {"items": [{"product_id": product["id"], "size": size, "qty": 1}], "idempotency_key": key},
                token=None,
            )
            invoice = payload.get("invoice") if isinstance(payload, dict) else None
            if status != 201 or not isinstance(invoice, dict):
                issues.append(f"POST /api/orders -> {status} ({payload.get('error', {}).get('code') if isinstance(payload, dict) else 'no body'})")
            else:
                if not re.match(r"^INV-\d{6}$", str(invoice.get("number", ""))):
                    issues.append(f"invoice number {invoice.get('number')!r} is not INV-000000 shaped")
                if invoice.get("status") != "paid" or invoice.get("source") != "storefront":
                    issues.append(f"invoice status/source unexpected: {invoice.get('status')}/{invoice.get('source')}")
                if invoice.get("total_paise") != product["price_paise"]:
                    issues.append(f"invoice total {invoice.get('total_paise')} != catalogue price {product['price_paise']}")
                status_after, payload_after = client.get("/api/products", token=None)
                now_products = payload_after.get("products", []) if isinstance(payload_after, dict) else []
                now = next((item for item in now_products if item.get("id") == product["id"]), None)
                if not now or now.get("stock") != before - 1:
                    issues.append(f"stock after order {now.get('stock') if now else '?'} != {before - 1}")
                order_detail.append(f"order {invoice.get('number')} for {product['id']} ({before}->{before - 1} in stock)")
            status, payload = client.post("/api/orders", {"items": []}, token=None)
            if status != 400:
                issues.append(f"empty order -> {status}, expected 400")
    except ConnectionError as error:
        issues.append(str(error))
    results["live_checkout"] = Check(
        "live_checkout",
        not issues,
        "script.js demo checkout is replaced via cloneNode; /api/orders reserves stock and returns a real invoice ("
        + ("; ".join(order_detail) or "no probe")
        + "), bag clears through [data-remove] and #cart-note shows the invoice number"
        if not issues
        else "; ".join(issues),
    )

    # -- admin_entry --------------------------------------------------------
    issues = []
    if not re.search(r'<a[^>]*id="owner-dashboard-link"[^>]*>', index_html):
        issues.append("storefront footer lacks #owner-dashboard-link")
    else:
        link_tag = re.search(r'<a[^>]*id="owner-dashboard-link"[^>]*>', index_html).group(0)
        if "hidden" not in link_tag or 'href="#owner-dashboard"' not in link_tag:
            issues.append("footer admin link is not a hidden placeholder at rest")
    missing = [marker for marker in ADMIN_ENTRY_JS_MARKERS if marker not in live_js]
    if missing:
        issues.append("live.js does not reveal the admin link: " + ", ".join(missing))
    try:
        status, headers, _ = client.request("GET", "/admin")
        location = headers.get("location", "")
        if status not in (301, 302, 307, 308) or location.rstrip("/") != "/admin":
            issues.append(f"GET /admin -> {status} Location {location!r}")
        status, headers, html = client.text("/admin/", token=None)
        if status != 200 or "text/html" not in headers.get("content-type", ""):
            issues.append(f"GET /admin/ -> {status}")
        else:
            for marker in (f"{escape(STORE_NAME)} Owner Console", 'href="app.css"', 'src="app.js"'):
                if marker not in html:
                    issues.append(f"/admin/ HTML lacks {marker}")
            if re.search(r"https?://", html):
                issues.append("/admin/ HTML references an external URL")
        status, headers, _ = client.request("GET", "/admin/app.js")
        if status != 200 or "javascript" not in headers.get("content-type", ""):
            issues.append(f"GET /admin/app.js -> {status}")
        status, headers, _ = client.request("GET", "/admin/app.css")
        if status != 200 or "css" not in headers.get("content-type", ""):
            issues.append(f"GET /admin/app.css -> {status}")
    except ConnectionError as error:
        issues.append(str(error))
    results["admin_entry"] = Check(
        "admin_entry",
        not issues,
        "hidden footer placeholder #owner-dashboard-link is revealed by live.js as /admin/; /admin redirects to /admin/ which serves the owner console (app.css + app.js, no external URLs)"
        if not issues
        else "; ".join(issues),
    )

    # -- checkout_retry_safe ------------------------------------------------
    issues = []
    if not live_js:
        issues.append("live.js was not built")
    missing = [marker for marker in RETRY_SAFE_MARKERS if marker not in live_js]
    if missing:
        issues.append("retry safety missing: " + ", ".join(missing))
    if "var key = makeKey();" in live_js:
        issues.append("a fresh idempotency key is minted inside the click handler on every press")
    results["checkout_retry_safe"] = Check(
        "checkout_retry_safe",
        not issues,
        "one idempotency key per cart signature is kept across failed/uncertain attempts; an in-flight guard plus disabled #cart-checkout and aria-busy block double submits; a new key is minted only when the bag changes"
        if not issues
        else "; ".join(issues),
    )

    ordered = {name: results[name] for name in UI_ALL_CHECKS}
    return ordered
