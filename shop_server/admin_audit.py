"""Owner console gate for the store: stock, invoices, sales overview, dashboard and safe checkout.

Verifier-Admin runs this audit. Gate v1 covers the API contract, auth guard,
stock control, invoice lifecycle, money integrity, sales overview, persistence
and the dashboard (static + served). Gate v2 adds the Tester-driven checks
order_atomicity and order_idempotency. Static dashboard checks double as the
first-pass UI review; live checks drive the real server over HTTP.
"""

from __future__ import annotations

import json
import re
import os
import sqlite3
import stat
import threading
import uuid
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path

from shop_pages.site import Check

from shop_pages.catalog import PRODUCTS, STORE_NAME

from .client import ApiClient
from .config import DASHBOARD_DIR, now_iso, today_utc
from .gates import MustHave, evaluate_gate, gate_check_names

ADMIN_V1_CHECKS = (
    "api_contract",
    "auth_guard",
    "stock_control",
    "invoice_flow",
    "money_integrity",
    "sales_overview",
    "persistence",
    "dashboard_ui",
    "xss_safe",
    "dashboard_http",
)
ADMIN_V2_CHECKS = ADMIN_V1_CHECKS + ("order_atomicity", "order_idempotency")

ADMIN_MUST_HAVES_V1 = (
    MustHave("AMH-01", "Store API & data contract", ("api_contract",)),
    MustHave("AMH-02", "Owner authentication & route guard", ("auth_guard",), "blocker"),
    MustHave("AMH-03", "Stock control & movement ledger", ("stock_control",)),
    MustHave("AMH-04", "Invoice lifecycle & money integrity", ("invoice_flow", "money_integrity")),
    MustHave("AMH-05", "Owner sales overview", ("sales_overview",)),
    MustHave("AMH-06", "Durable SQLite persistence", ("persistence",)),
    MustHave("AMH-07", "Accessible, XSS-safe owner dashboard", ("dashboard_ui", "xss_safe", "dashboard_http")),
)
ADMIN_MUST_HAVES_V2 = ADMIN_MUST_HAVES_V1 + (
    MustHave("AMH-08", "Atomic checkout under concurrency", ("order_atomicity",), "blocker"),
    MustHave("AMH-09", "Idempotent order submission", ("order_idempotency",), "blocker"),
)

DASHBOARD_WIRING_MARKERS = (
    "/api/admin/login",
    "/api/admin/session",
    "/api/admin/overview",
    "/api/admin/products",
    "/api/admin/invoices",
    "/stock",
    "/void",
    '"Authorization"',
    "Bearer ",
    "sessionStorage",
    "function api(",
    "function renderOverview",
    "function renderStock",
    "function renderInvoices",
    "function openStockDialog",
    "function openInvoice",
    "function invoiceRow",
)


PRODUCT_IDS = [item["id"] for item in PRODUCTS]
OWNER_TITLE = f"{escape(STORE_NAME)} Owner Console"


def admin_must_haves(version: int) -> tuple[MustHave, ...]:
    if version == 1:
        return ADMIN_MUST_HAVES_V1
    if version == 2:
        return ADMIN_MUST_HAVES_V2
    raise ValueError(f"unknown Owner Console Gate version: {version}")


def evaluate_admin_gate(version: int, results: dict):
    return evaluate_gate(admin_must_haves(version), results, gate_key="admin", version=version)


def admin_check_names(version: int) -> list[str]:
    return gate_check_names(admin_must_haves(version))


def _err_code(payload: object) -> str | None:
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return payload["error"].get("code")
    return None


def _err_msg(payload: object) -> str:
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return str(payload["error"].get("message", ""))
    return ""


# ---------------------------------------------------------------------------
# Static dashboard audit
# ---------------------------------------------------------------------------


class _TagParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str], int, int]] = []
        self._label_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        spec = {key: (value or "") for key, value in attrs}
        if tag == "label":
            self._label_depth += 1
        self.tags.append((tag, spec, self.getpos()[0], self._label_depth))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "label" and self._label_depth > 0:
            self._label_depth -= 1


def audit_dashboard_files(dashboard_dir: Path | str = DASHBOARD_DIR) -> dict[str, Check]:
    dashboard_dir = Path(dashboard_dir)
    paths = {name: dashboard_dir / name for name in ("index.html", "app.css", "app.js")}
    missing_files = [name for name, path in paths.items() if not path.is_file()]
    if missing_files:
        detail = "dashboard files missing: " + ", ".join(missing_files)
        return {
            "dashboard_ui": Check("dashboard_ui", False, detail),
            "xss_safe": Check("xss_safe", False, detail),
        }
    html = paths["index.html"].read_text()
    css = paths["app.css"].read_text()
    js = paths["app.js"].read_text()

    parser = _TagParser()
    parser.feed(html)
    parser.close()
    tags = parser.tags
    by_id = {attrs["id"]: attrs for tag, attrs, line, depth in tags if attrs.get("id")}
    names = {tag for tag, _, _, _ in tags}

    issues: list[str] = []

    # structure
    html_tags = [attrs for tag, attrs, _, _ in tags if tag == "html"]
    if not (html_tags and html_tags[0].get("lang", "").strip()):
        issues.append("html[lang] missing")
    if not any(tag == "meta" and attrs.get("name") == "viewport" and "width=device-width" in attrs.get("content", "") for tag, attrs, _, _ in tags):
        issues.append("responsive viewport meta missing")
    if not re.search(r"<title>[^<]+</title>", html):
        issues.append("<title> missing")
    if "main" not in names or "main" not in {tag for tag, attrs, _, _ in tags if attrs.get("id") == "main"}:
        issues.append("main#main landmark missing")
    if "h1" not in names:
        issues.append("no h1 heading")
    for panel in ("tab-overview", "tab-stock", "tab-invoices"):
        if panel not in by_id:
            issues.append(f"panel #{panel} missing")
    dialogs = [(attrs, line) for tag, attrs, line, _ in tags if tag == "dialog"]
    if len(dialogs) < 5:
        issues.append(f"{len(dialogs)} dialogs found, expected at least 5")
    for attrs, line in dialogs:
        target = attrs.get("aria-labelledby", "")
        if not target or target not in by_id:
            issues.append(f"dialog at line {line} lacks a valid aria-labelledby target")
    th_cols = sum(1 for tag, attrs, _, _ in tags if tag == "th" and attrs.get("scope") == "col")
    if th_cols < 5:
        issues.append(f"only {th_cols} th[scope=col] table headers")

    # labels
    label_fors = {attrs.get("for") for tag, attrs, _, _ in tags if tag == "label" and attrs.get("for")}
    unlabelled: list[str] = []
    control_count = 0
    for tag, attrs, line, depth in tags:
        if tag not in ("input", "select", "textarea"):
            continue
        if tag == "input" and attrs.get("type", "text") in ("hidden", "submit", "button", "reset", "image"):
            continue
        control_count += 1
        labelled = bool(attrs.get("aria-label") or attrs.get("aria-labelledby"))
        labelled = labelled or bool(attrs.get("id") and attrs.get("id") in label_fors) or depth > 0
        if not labelled:
            unlabelled.append(f"{tag}#{attrs.get('id') or '?'} (line {line})")
    if unlabelled:
        issues.append(f"{len(unlabelled)} unlabelled controls: " + ", ".join(unlabelled[:6]))
    if len(label_fors) < 8:
        issues.append(f"only {len(label_fors)} label[for] associations")

    # live regions
    live_regions = sum(1 for tag, attrs, _, _ in tags if attrs.get("role") == "status" and attrs.get("aria-live") == "polite")
    if live_regions < 4:
        issues.append(f"{live_regions} live status regions (role=status + aria-live=polite), expected at least 4")

    # button names
    unnamed: list[str] = []
    button_total = 0
    for match in re.finditer(r"<button\b([^>]*)>(.*?)</button>", html, re.S):
        button_total += 1
        attrs_raw, inner = match.group(1), match.group(2)
        text = " ".join(unescape(re.sub(r"<[^>]+>", " ", inner)).split())
        has_label = bool(re.search(r'aria-label(?:ledby)?\s*=\s*"[^"]+"', attrs_raw)) or bool(re.search(r"[A-Za-z0-9]", text))
        if not has_label:
            id_match = re.search(r'id="([^"]+)"', attrs_raw)
            unnamed.append("#" + id_match.group(1) if id_match else "<button>")
    if unnamed:
        issues.append(f"{len(unnamed)} unnamed buttons: " + ", ".join(unnamed))

    # accessible CSS
    css_markers = {
        ":focus-visible": ":focus-visible" in css,
        "prefers-reduced-motion": "prefers-reduced-motion" in css,
        "@media (max-width": "@media (max-width" in css,
        ".skip-link": ".skip-link" in css,
    }
    if not all(css_markers.values()):
        issues.append("CSS missing: " + ", ".join(name for name, ok in css_markers.items() if not ok))

    # wiring
    js_missing = [marker for marker in DASHBOARD_WIRING_MARKERS if marker not in js]
    if js_missing:
        issues.append("app.js lacks wiring: " + ", ".join(js_missing))

    checks: dict[str, Check] = {}
    checks["dashboard_ui"] = Check(
        "dashboard_ui",
        not issues,
        (
            f"accessible console: {control_count} labelled controls ({len(label_fors)} label[for]), {live_regions} live regions, "
            f"all {button_total} buttons named, {len(dialogs)} labelled dialogs, {th_cols} th[scope=col], focus/reduced-motion/responsive CSS, app.js wired to the admin API"
            if not issues
            else "; ".join(issues)
        ),
    )

    xss_issues: list[str] = []
    forbidden = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "srcdoc")
    sinks = [marker for marker in forbidden if marker in js]
    if sinks:
        xss_issues.append("unsafe HTML sinks in app.js: " + ", ".join(sinks))
    for marker in ("textContent", "document.createElement", "createTextNode"):
        if marker not in js:
            xss_issues.append(f"app.js lacks {marker} DOM builder evidence")
    if re.search(r"\son[a-z]+\s*=", html):
        xss_issues.append("inline event handler attribute in dashboard HTML")
    if "javascript:" in html.lower() or "javascript:" in js.lower():
        xss_issues.append("javascript: URL in dashboard assets")
    checks["xss_safe"] = Check(
        "xss_safe",
        not xss_issues,
        "app.js builds every row, list and dialog with createElement/createTextNode/textContent; no innerHTML/outerHTML/document.write/eval, no inline handlers, no javascript: URLs"
        if not xss_issues
        else "; ".join(xss_issues),
    )
    return checks


# ---------------------------------------------------------------------------
# Live admin audit
# ---------------------------------------------------------------------------


def _safe_check(name: str, fn) -> Check:
    try:
        ok, detail = fn()
        return Check(name, bool(ok), detail)
    except ConnectionError as error:
        return Check(name, False, f"server unreachable: {error}")
    except Exception as error:  # an audit must report, not crash the Gate
        return Check(name, False, f"audit error: {type(error).__name__}: {error}")


def _login(ctx: dict) -> ApiClient:
    admin = ApiClient(ctx["base_url"])
    status, payload = admin.login(ctx["passcode"])
    if status != 200 or not admin.token:
        raise RuntimeError(f"owner login failed: {status} {payload}")
    return admin


def _products_by_id(admin: ApiClient) -> dict[str, dict]:
    status, payload = admin.get("/api/admin/products")
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"GET /api/admin/products -> {status}")
    return {product["id"]: product for product in payload.get("products", [])}


def _check_api_contract(ctx: dict) -> tuple[bool, str]:
    client = ctx["client"]
    issues: list[str] = []
    status, payload = client.get("/api/health", token=None)
    health = payload.get("health") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(health, dict) or health.get("status") != "ok":
        issues.append(f"GET /api/health -> {status}")
    elif not isinstance(health.get("stage"), int):
        issues.append("health.stage is not an integer")

    status, payload = client.get("/api/products", token=None)
    products = payload.get("products") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(products, list):
        issues.append(f"GET /api/products -> {status}")
    else:
        if len(products) < 8:
            issues.append(f"{len(products)} public products, expected at least 8")
        required = {"id", "name", "category", "price_paise", "stock", "low_stock", "sizes", "colors", "image", "active"}
        for product in products:
            missing = required - set(product)
            if missing:
                issues.append(f"{product.get('id')} missing {sorted(missing)}")
                break
            if type(product.get("price_paise")) is not int or type(product.get("stock")) is not int or type(product.get("low_stock")) is not int:
                issues.append(f"{product.get('id')} price/stock fields are not integers")
                break
        if not all(product.get("active") is True for product in products):
            issues.append("public catalogue exposes inactive products")

    status, payload = client.post("/api/orders", {"items": []}, token=None)
    if status != 400 or _err_code(payload) != "invalid_request":
        issues.append(f"empty order -> {status}/{_err_code(payload)}, expected 400 invalid_request")
    status, payload = client.post("/api/orders", {"items": [{"product_id": "no-such-piece", "qty": 1}]}, token=None)
    if status != 422 or _err_code(payload) != "unknown_product":
        issues.append(f"unknown product order -> {status}/{_err_code(payload)}, expected 422 unknown_product")
    status, payload = client.get("/api/no-such-endpoint", token=None)
    if status != 404 or _err_code(payload) != "not_found":
        issues.append(f"unknown API route -> {status}/{_err_code(payload)}, expected 404 not_found")
    return (
        not issues,
        "health, public catalogue (8+ products, integer paise/stock), order validation 400/422 and 404 error envelope all match the contract"
        if not issues
        else "; ".join(issues),
    )


def _check_auth_guard(ctx: dict) -> tuple[bool, str]:
    client = ctx["client"]
    issues: list[str] = []
    for path in ("/api/admin/overview", "/api/admin/invoices", "/api/admin/invoices/1", "/api/admin/products"):
        status, payload = client.get(path, token=None)
        if status != 401:
            issues.append(f"unauthenticated GET {path} -> {status} (expected 401)")
    for path, body in (
        ("/api/admin/products", {"id": "forged-piece"}),
        (f"/api/admin/products/{PRODUCT_IDS[1]}/stock", {"delta": 1}),
        ("/api/admin/invoices", {"items": []}),
        ("/api/admin/invoices/1/void", {}),
        ("/api/admin/logout", {}),
    ):
        status, payload = client.post(path, body, token=None)
        if status != 401:
            issues.append(f"unauthenticated POST {path} -> {status} (expected 401)")
    status, payload = client.get("/api/admin/overview", token="not-a-real-token")
    if status != 401:
        issues.append(f"forged bearer token on GET /api/admin/overview -> {status} (expected 401)")
    status, payload = client.post("/api/admin/login", {"passcode": "wrong-passcode"}, token=None)
    if status != 401 or _err_code(payload) != "invalid_passcode":
        issues.append(f"wrong passcode -> {status}/{_err_code(payload)}, expected 401 invalid_passcode")

    admin = ApiClient(ctx["base_url"])
    status, payload = admin.login(ctx["passcode"])
    session = payload.get("session") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(session, dict) or not isinstance(session.get("token"), str):
        issues.append(f"owner login -> {status}")
    else:
        if len(session["token"]) < 20:
            issues.append("session token is shorter than 20 characters")
        status, payload = admin.get("/api/admin/session")
        if status != 200 or (payload.get("session") or {}).get("label") != "owner":
            issues.append(f"GET /api/admin/session with token -> {status}")
        status, payload = admin.get("/api/admin/overview")
        if status != 200:
            issues.append(f"authenticated GET /api/admin/overview -> {status}")
        status, payload = admin.post("/api/admin/logout", {})
        if status != 200:
            issues.append(f"POST /api/admin/logout -> {status}")
        status, payload = admin.get("/api/admin/session")
        if status != 401:
            issues.append(f"session still accepted after logout -> {status} (expected 401)")
    return (
        not issues,
        "every admin read and write rejects missing or forged bearer tokens with 401; wrong passcode 401; a valid login works until logout revokes the session"
        if not issues
        else "; ".join(issues),
    )


def _check_stock_control(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    target = PRODUCT_IDS[1]
    original = _products_by_id(admin)[target]["stock"]
    notes: list[str] = []
    try:
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": 7, "note": "audit count"})
        if status != 200:
            issues.append(f"set stock -> {status}/{_err_code(payload)}")
        else:
            product, movement = payload["product"], payload["movement"]
            if product["stock"] != 7:
                issues.append(f"stock after set 7 is {product['stock']}")
            if movement["delta"] != 7 - original or movement["balance_after"] != 7 or movement["reason"] != "set" or movement["invoice_id"] is not None:
                issues.append(f"set movement unexpected: {movement}")
            notes.append(f"set 7 (delta {7 - original:+d})")
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"delta": 5, "note": "audit delivery"})
        if status != 200 or payload["product"]["stock"] != 12:
            issues.append(f"delta +5 -> {status}/{payload.get('product', {}).get('stock') if isinstance(payload, dict) else None}")
        else:
            movement = payload["movement"]
            if movement["delta"] != 5 or movement["balance_after"] != 12 or movement["reason"] != "restock":
                issues.append(f"restock movement unexpected: {movement}")
            notes.append("restock +5 -> 12")
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"delta": -2, "note": "audit sample"})
        if status != 200 or payload["product"]["stock"] != 10:
            issues.append(f"delta -2 -> {status}/{payload.get('product', {}).get('stock') if isinstance(payload, dict) else None}")
        else:
            movement = payload["movement"]
            if movement["delta"] != -2 or movement["balance_after"] != 10:
                issues.append(f"-2 movement unexpected: {movement}")
            notes.append("remove -2 -> 10")
        for bad_body, label in (
            ({"set": -1}, "negative set"),
            ({"delta": -999}, "oversell reduction"),
            ({"set": 5, "delta": 1}, "both set and delta"),
            ({}, "neither set nor delta"),
            ({"delta": "5"}, "string delta"),
            ({"set": 2.5}, "fractional set"),
        ):
            status, payload = admin.post(f"/api/admin/products/{target}/stock", bad_body)
            expected = 409 if label == "oversell reduction" else 400
            expected_code = "insufficient_stock" if expected == 409 else "invalid_request"
            if status != expected or _err_code(payload) != expected_code:
                issues.append(f"{label} -> {status}/{_err_code(payload)}, expected {expected} {expected_code}")
        status, payload = admin.get("/api/products", token=None)
        public = next((item for item in payload.get("products", []) if item["id"] == target), None) if isinstance(payload, dict) else None
        if not public or public["stock"] != 10:
            issues.append(f"public /api/products shows stock {public['stock'] if public else '?'}, expected 10")
    finally:
        try:
            admin.post(f"/api/admin/products/{target}/stock", {"set": original, "note": "audit restore"})
        except Exception:
            pass
    return (
        not issues,
        f"{target}: {', '.join(notes)}; negative/oversell/ambiguous/typed adjustments rejected; public stock reflects the ledger; restored to {original}"
        if not issues
        else "; ".join(issues),
    )


def _check_invoice_flow(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    base_overview = admin.get("/api/admin/overview")[1]["overview"]
    products = _products_by_id(admin)
    target, other = products[PRODUCT_IDS[2]], products[PRODUCT_IDS[6]]
    size = target["sizes"][0] if target["sizes"] else ""
    other_size = other["sizes"][0] if other["sizes"] else ""
    stock0 = target["stock"]
    created: list[int] = []
    notes: list[str] = []
    try:
        status, payload = admin.post("/api/admin/invoices", {
            "items": [{"product_id": target["id"], "size": size, "qty": 2}],
            "customer_name": "Gate Audit", "customer_email": "audit@example.com",
            "notes": "invoice flow", "discount_paise": 10000,
        })
        invoice = payload.get("invoice") if isinstance(payload, dict) else None
        if status != 201 or not isinstance(invoice, dict):
            return False, f"create manual invoice -> {status}/{_err_code(payload)}: {_err_msg(payload)}"
        created.append(invoice["id"])
        expected_sub = 2 * target["price_paise"]
        if not re.match(r"^INV-\d{6}$", str(invoice["number"])):
            issues.append(f"invoice number {invoice['number']!r} is not INV-000000 shaped")
        if invoice["subtotal_paise"] != expected_sub or invoice["discount_paise"] != 10000 or invoice["total_paise"] != expected_sub - 10000:
            issues.append(f"totals wrong: subtotal {invoice['subtotal_paise']}, discount {invoice['discount_paise']}, total {invoice['total_paise']}")
        if invoice["status"] != "paid" or invoice["source"] != "manual" or invoice["customer_name"] != "Gate Audit" or invoice["customer_email"] != "audit@example.com":
            issues.append("invoice status/source/customer fields wrong")
        items = invoice.get("items") or []
        if len(items) != 1 or items[0]["qty"] != 2 or items[0]["size"] != size or items[0]["line_total_paise"] != expected_sub:
            issues.append(f"invoice item snapshot wrong: {items}")
        if invoice.get("item_count") != 2:
            issues.append(f"item_count {invoice.get('item_count')} != 2")
        stock_after = _products_by_id(admin)[target["id"]]["stock"]
        if stock_after != stock0 - 2:
            issues.append(f"stock after invoice is {stock_after}, expected {stock0 - 2}")
        status, detail = admin.get(f"/api/admin/invoices/{invoice['id']}")
        if status != 200 or detail["invoice"]["number"] != invoice["number"] or detail["invoice"]["items"][0]["qty"] != 2:
            issues.append(f"GET invoice detail -> {status}")
        notes.append(f"{invoice['number']} 2x {target['id']} total {invoice['total_paise']}")

        status2, payload2 = admin.post("/api/admin/invoices", {"items": [{"product_id": other["id"], "size": other_size, "qty": 1}]})
        invoice2 = payload2.get("invoice") if isinstance(payload2, dict) else None
        if status2 != 201 or not isinstance(invoice2, dict):
            issues.append(f"second manual invoice -> {status2}/{_err_code(payload2)}")
        else:
            created.append(invoice2["id"])
            seq1 = int(invoice["number"].split("-")[1])
            seq2 = int(invoice2["number"].split("-")[1])
            if seq2 != seq1 + 1:
                issues.append(f"invoice numbers not sequential: {invoice['number']} then {invoice2['number']}")
            if invoice2["customer_name"] != "Walk-in customer":
                issues.append(f"manual default customer is {invoice2['customer_name']!r}, expected 'Walk-in customer'")
            notes.append(f"next number {invoice2['number']}")
            status_paid, paid = admin.get("/api/admin/invoices?status=paid&limit=100")
            paid_numbers = [row["number"] for row in (paid.get("invoices") or [])] if isinstance(paid, dict) else []
            if invoice["number"] not in paid_numbers or invoice2["number"] not in paid_numbers:
                issues.append("paid filter does not include the new invoices")
            status_void, voided = admin.get("/api/admin/invoices?status=void&limit=100")
            void_numbers = [row["number"] for row in (voided.get("invoices") or [])] if isinstance(voided, dict) else []
            if invoice["number"] in void_numbers:
                issues.append("paid invoice shows up in the void filter")

        status_v, payload_v = admin.post(f"/api/admin/invoices/{invoice['id']}/void", {})
        if status_v != 200 or payload_v["invoice"]["status"] != "void" or not payload_v["invoice"].get("voided_at"):
            issues.append(f"void -> {status_v}/{_err_code(payload_v)}")
        else:
            notes.append(f"void {invoice['number']} restored 2 units")
        if _products_by_id(admin)[target["id"]]["stock"] != stock0:
            issues.append("void did not restore stock")
        status_again, payload_again = admin.post(f"/api/admin/invoices/{invoice['id']}/void", {})
        if status_again != 409 or _err_code(payload_again) != "already_void":
            issues.append(f"second void -> {status_again}/{_err_code(payload_again)}, expected 409 already_void")
        overview = admin.get("/api/admin/overview")[1]["overview"]
        expected_sales = base_overview["total_sales_paise"] + (invoice2["total_paise"] if invoice2 else 0)
        if overview["paid_invoices"] != base_overview["paid_invoices"] + 1:
            issues.append(f"overview paid_invoices {overview['paid_invoices']} != {base_overview['paid_invoices'] + 1}")
        if overview["void_invoices"] != base_overview["void_invoices"] + 1:
            issues.append(f"overview void_invoices {overview['void_invoices']} != {base_overview['void_invoices'] + 1}")
        if overview["total_sales_paise"] != expected_sales:
            issues.append(f"voided invoice still in total sales: {overview['total_sales_paise']} != {expected_sales}")

        status_bad, payload_bad = admin.post("/api/admin/invoices", {"items": [{"product_id": target["id"], "size": size, "qty": 1}], "discount_paise": 10**9})
        if status_bad != 400:
            issues.append(f"discount above subtotal -> {status_bad}, expected 400")
        status_ghost, payload_ghost = admin.post("/api/admin/invoices", {"items": [{"product_id": "ghost-piece", "qty": 1}]})
        if status_ghost != 422 or _err_code(payload_ghost) != "unknown_product":
            issues.append(f"unknown product invoice -> {status_ghost}/{_err_code(payload_ghost)}, expected 422 unknown_product")
        cheapest = min(_products_by_id(admin).values(), key=lambda item: item["stock"])
        if cheapest["stock"] < 50:
            status_short, payload_short = admin.post("/api/admin/invoices", {"items": [{"product_id": cheapest["id"], "size": (cheapest["sizes"][0] if cheapest["sizes"] else ""), "qty": cheapest["stock"] + 1}]})
            if status_short != 409 or _err_code(payload_short) != "insufficient_stock":
                issues.append(f"oversized invoice -> {status_short}/{_err_code(payload_short)}, expected 409 insufficient_stock")
    finally:
        for invoice_id in created:
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
    return (
        not issues,
        "; ".join(notes) + "; sequential numbering, paid/void filters, stock restore and overview exclusion verified"
        if not issues
        else "; ".join(issues),
    )


def _check_money_integrity(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    product = _products_by_id(admin)[PRODUCT_IDS[1]]
    size = product["sizes"][0] if product["sizes"] else ""
    price = product["price_paise"]
    stock0 = product["stock"]
    created: list[int] = []
    try:
        status, payload = admin.post("/api/admin/invoices", {
            "items": [
                {"product_id": PRODUCT_IDS[1], "size": size, "qty": 1, "unit_price_paise": 1, "line_total_paise": 1},
                {"product_id": PRODUCT_IDS[1], "size": size, "qty": 2},
            ],
            "discount_paise": 5000,
        })
        invoice = payload.get("invoice") if isinstance(payload, dict) else None
        if status != 201 or not isinstance(invoice, dict):
            return False, f"create invoice -> {status}/{_err_code(payload)}: {_err_msg(payload)}"
        created.append(invoice["id"])
        items = invoice.get("items") or []
        if len(items) != 1:
            issues.append(f"{len(items)} invoice lines after merging duplicate lines, expected 1")
        else:
            item = items[0]
            if item["qty"] != 3:
                issues.append(f"merged qty {item['qty']} != 3")
            if item["unit_price_paise"] != price or item["line_total_paise"] != 3 * price:
                issues.append(f"server pricing not used: unit {item['unit_price_paise']} (expected {price}), line {item['line_total_paise']} (expected {3 * price}); client-supplied price must be ignored")
        if invoice["subtotal_paise"] != 3 * price or invoice["discount_paise"] != 5000 or invoice["total_paise"] != 3 * price - 5000:
            issues.append(f"subtotal/discount/total wrong: {invoice['subtotal_paise']}/{invoice['discount_paise']}/{invoice['total_paise']}")
        for field in ("subtotal_paise", "discount_paise", "total_paise", "item_count"):
            if type(invoice[field]) is not int:
                issues.append(f"{field} is not an integer")
        for item in items:
            for field in ("qty", "unit_price_paise", "line_total_paise"):
                if type(item[field]) is not int:
                    issues.append(f"item {field} is not an integer")
        stock_after = _products_by_id(admin)[PRODUCT_IDS[1]]["stock"]
        if stock_after != stock0 - 3:
            issues.append(f"stock after 3 units is {stock_after}, expected {stock0 - 3}")
        overview = admin.get("/api/admin/overview")[1]["overview"]
        for field in ("total_sales_paise", "average_order_paise", "inventory_value_paise", "units_sold"):
            if type(overview[field]) is not int:
                issues.append(f"overview {field} is not an integer")
        status, public = admin.get("/api/products", token=None)
        if any(type(item.get("price_paise")) is not int for item in public.get("products", [])):
            issues.append("public price_paise is not always an integer")
        app_js = ""
        app_path = Path(ctx["dashboard_dir"], "app.js")
        if app_path.is_file():
            app_js = app_path.read_text()
        for marker in ("rupeesToPaise", "Math.round(value * 100)", "value / 100", "Intl.NumberFormat"):
            if marker not in app_js:
                issues.append(f"dashboard app.js lacks money marker {marker}")
    finally:
        for invoice_id in created:
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
    return (
        not issues,
        f"all amounts are integer paise; client-supplied prices ignored; duplicate lines merged (3 × {price} = {3 * price} − 5000 discount = {3 * price - 5000}); dashboard converts rupees↔paise with Math.round"
        if not issues
        else "; ".join(issues),
    )


def _check_sales_overview(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    overview0 = admin.get("/api/admin/overview")[1]["overview"]
    products = _products_by_id(admin)
    bias, tee, kurta = products[PRODUCT_IDS[5]], products[PRODUCT_IDS[1]], products[PRODUCT_IDS[2]]
    bias_stock0 = bias["stock"]
    bias_size = bias["sizes"][0] if bias["sizes"] else ""
    tee_size = tee["sizes"][0] if tee["sizes"] else ""
    kurta_size = kurta["sizes"][0] if kurta["sizes"] else ""
    created: list[int] = []
    today = today_utc()
    try:
        raise_to = max(60, bias_stock0)
        admin.post(f"/api/admin/products/{PRODUCT_IDS[5]}/stock", {"set": raise_to, "note": "overview audit stock"})

        status_d, payload_d = admin.post("/api/admin/invoices", {"items": [{"product_id": PRODUCT_IDS[2], "size": kurta_size, "qty": 1}], "notes": "audit void me"})
        inv_d = payload_d.get("invoice") if isinstance(payload_d, dict) else None
        if status_d != 201 or not isinstance(inv_d, dict):
            return False, f"setup manual invoice -> {status_d}/{_err_code(payload_d)}"
        created.append(inv_d["id"])
        admin.post(f"/api/admin/invoices/{inv_d['id']}/void", {})

        status_a, payload_a = admin.post("/api/admin/invoices", {"items": [{"product_id": PRODUCT_IDS[5], "size": bias_size, "qty": 30}], "customer_name": "Overview Audit"})
        inv_a = payload_a.get("invoice") if isinstance(payload_a, dict) else None
        if status_a != 201 or not isinstance(inv_a, dict):
            return False, f"setup manual invoice A -> {status_a}/{_err_code(payload_a)}: {_err_msg(payload_a)}"
        created.append(inv_a["id"])

        public = ApiClient(ctx["base_url"])
        key = "overview-audit-" + uuid.uuid4().hex[:10]
        status_b, payload_b = public.post("/api/orders", {"items": [{"product_id": PRODUCT_IDS[1], "size": tee_size, "qty": 2}], "idempotency_key": key, "customer_name": "Online Audit"}, token=None)
        inv_b = payload_b.get("invoice") if isinstance(payload_b, dict) else None
        if status_b not in (200, 201) or not isinstance(inv_b, dict):
            return False, f"setup online order B -> {status_b}/{_err_code(payload_b)}: {_err_msg(payload_b)}"
        created.append(inv_b["id"])

        t1 = inv_a["total_paise"]
        t2 = inv_b["total_paise"]
        overview = admin.get("/api/admin/overview")[1]["overview"]
        expected_paid = overview0["paid_invoices"] + 2
        expected_void = overview0["void_invoices"] + 1
        expected_total = overview0["total_sales_paise"] + t1 + t2
        expected_units = overview0["units_sold"] + 30 + 2
        if overview["paid_invoices"] != expected_paid:
            issues.append(f"paid_invoices {overview['paid_invoices']} != {expected_paid}")
        if overview["void_invoices"] != expected_void:
            issues.append(f"void_invoices {overview['void_invoices']} != {expected_void}")
        if overview["total_sales_paise"] != expected_total:
            issues.append(f"total_sales_paise {overview['total_sales_paise']} != {expected_total}")
        if overview["units_sold"] != expected_units:
            issues.append(f"units_sold {overview['units_sold']} != {expected_units}")
        if overview["average_order_paise"] != round(expected_total / expected_paid):
            issues.append(f"average_order_paise {overview['average_order_paise']} != {round(expected_total / expected_paid)}")

        days = overview.get("sales_last_7_days") or []
        if len(days) != 7 or [day["date"] for day in days] != sorted(day["date"] for day in days):
            issues.append("sales_last_7_days is not 7 ascending days")
        elif days[-1]["date"] != today:
            issues.append(f"last chart day {days[-1]['date']} != today {today}")
        else:
            base_week = sum(day["total_paise"] for day in overview0["sales_last_7_days"])
            now_week = sum(day["total_paise"] for day in days)
            if now_week - base_week != t1 + t2:
                issues.append(f"7-day sales delta {now_week - base_week} != {t1 + t2}")
            if days[-1]["date"] == overview0["sales_last_7_days"][-1]["date"] and days[-1]["total_paise"] - overview0["sales_last_7_days"][-1]["total_paise"] != t1 + t2:
                issues.append("today's bucket does not include both new paid invoices")
            if any(not isinstance(day["total_paise"], int) for day in days):
                issues.append("chart totals are not integers")

        top = overview.get("top_sellers") or []
        if not top or top[0].get("product_id") != PRODUCT_IDS[5] or top[0].get("units", 0) < 30 or top[0].get("revenue_paise", 0) < t1:
            issues.append(f"top seller unexpected: {top[:1]}")
        if [row["units"] for row in top] != sorted((row["units"] for row in top), reverse=True):
            issues.append("top_sellers not ordered by units")

        expected_low = sorted(
            [
                {"id": product["id"], "name": product["name"], "stock": product["stock"], "low_stock": product["low_stock"]}
                for product in _products_by_id(admin).values()
                if product["active"] and product["stock"] <= product["low_stock"]
            ],
            key=lambda row: (row["stock"], row["name"]),
        )
        if overview.get("low_stock") != expected_low or overview.get("low_stock_count") != len(expected_low):
            issues.append(f"low_stock mismatch: overview {overview.get('low_stock')} vs expected {expected_low}")
        recent = overview.get("recent_invoices") or []
        if not recent or recent[0].get("id") != inv_b["id"] or recent[0].get("status") != "paid":
            issues.append(f"recent_invoices[0] is not the newest invoice {inv_b['number']}")
        if len(recent) > 5:
            issues.append("recent_invoices returns more than 5 rows")
        movements = overview.get("recent_movements") or []
        if not movements or any(not isinstance(row.get("balance_after"), int) or not isinstance(row.get("delta"), int) for row in movements):
            issues.append("recent_movements missing integer balance/delta")
        if not isinstance(overview.get("inventory_value_paise"), int) or overview["inventory_value_paise"] <= 0:
            issues.append("inventory_value_paise missing or non-positive")
    finally:
        for invoice_id in created:
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
        try:
            admin.post(f"/api/admin/products/{PRODUCT_IDS[5]}/stock", {"set": bias_stock0, "note": "overview audit restore"})
        except Exception:
            pass
    return (
        not issues,
        f"after 30× manual + 2× online + 1 voided: paid +2, void +1, total +{t1 + t2} paise, units +32, average, 7-day chart, top sellers, low-stock list, recent invoices and movements all reconcile"
        if not issues
        else "; ".join(issues),
    )


def _check_persistence(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    store = ctx["store"]
    path = Path(store.path)
    product = _products_by_id(admin)[PRODUCT_IDS[0]]
    pid = product["id"]
    size = product["sizes"][0] if product["sizes"] else ""
    stock0 = product["stock"]
    created: list[int] = []
    conn: sqlite3.Connection | None = None
    try:
        if not path.is_file():
            return False, f"database file {path} does not exist"
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"products", "invoices", "invoice_items", "stock_movements", "sessions", "counters", "settings"}
        if not required.issubset(tables):
            issues.append("missing tables: " + ", ".join(sorted(required - tables)))
        journal = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        if journal != "wal":
            issues.append(f"journal_mode is {journal}, expected wal")
        hash_row = conn.execute("SELECT value FROM settings WHERE key = 'passcode_hash'").fetchone()
        if not hash_row or not str(hash_row["value"]).startswith("pbkdf2_sha256$"):
            issues.append("passcode is not stored as a PBKDF2 hash")
        elif ctx["passcode"] in str(hash_row["value"]):
            issues.append("plaintext passcode found inside the stored hash")
        passcode_path = Path(store.passcode_path)
        if not passcode_path.is_file():
            issues.append("owner-passcode.txt missing")
        else:
            mode = stat.S_IMODE(passcode_path.stat().st_mode)
            if os.name != "nt" and mode != 0o600:  # Windows uses folder permissions instead
                issues.append(f"owner-passcode.txt mode is {oct(mode)}, expected 0o600")
            if passcode_path.read_text().strip() != ctx["passcode"]:
                issues.append("owner-passcode.txt does not match the working passcode")

        status, payload = admin.post("/api/admin/invoices", {"items": [{"product_id": pid, "size": size, "qty": 2}], "customer_name": "Persistence Audit"})
        invoice = payload.get("invoice") if isinstance(payload, dict) else None
        if status != 201 or not isinstance(invoice, dict):
            return False, f"create invoice -> {status}/{_err_code(payload)}: {_err_msg(payload)}"
        created.append(invoice["id"])
        row = conn.execute("SELECT * FROM invoices WHERE number = ?", (invoice["number"],)).fetchone()
        if row is None or int(row["total_paise"]) != invoice["total_paise"] or row["status"] != "paid" or row["source"] != "manual":
            issues.append("invoice row not committed with the API values")
        item_rows = conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice["id"],)).fetchall()
        if len(item_rows) != 1 or int(item_rows[0]["qty"]) != 2 or int(item_rows[0]["line_total_paise"]) != invoice["total_paise"]:
            issues.append("invoice_items rows do not match the invoice")
        move_rows = conn.execute("SELECT * FROM stock_movements WHERE invoice_id = ? AND product_id = ?", (invoice["id"], pid)).fetchall()
        if len(move_rows) != 1 or int(move_rows[0]["delta"]) != -2 or move_rows[0]["reason"] != "sale":
            issues.append("stock movement for the sale not logged")
        db_stock = conn.execute("SELECT stock FROM products WHERE id = ?", (pid,)).fetchone()["stock"]
        if int(db_stock) != stock0 - 2:
            issues.append(f"database stock {db_stock} != {stock0 - 2}")
        sessions = [row["token_hash"] for row in conn.execute("SELECT token_hash FROM sessions").fetchall()]
        if any(row == admin.token for row in sessions):
            issues.append("raw session token stored in the database")
        if not sessions or any(len(str(row)) != 64 for row in sessions):
            issues.append("session tokens are not stored as sha256 hashes")
        db_products = int(conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"])
        api_products = len(_products_by_id(admin))
        if db_products != api_products:
            issues.append(f"database products {db_products} != API {api_products}")
    finally:
        if conn is not None:
            conn.close()
        for invoice_id in created:
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
    return (
        not issues,
        f"SQLite WAL at {path} with all 7 tables; invoice, items and sale movement read back directly from the DB; passcode is PBKDF2, sessions are sha256 hashes, owner-passcode.txt is 0600"
        if not issues
        else "; ".join(issues),
    )


def _check_dashboard_http(ctx: dict) -> tuple[bool, str]:
    client = ctx["client"]
    issues: list[str] = []
    status, headers, _ = client.request("GET", "/admin/")
    if status != 301 and status != 302:
        # /admin/ is the canonical page; only /admin should redirect
        pass
    status, headers, _ = client.request("GET", "/admin")
    if status not in (301, 302, 307, 308) or headers.get("location", "").rstrip("/") != "/admin":
        issues.append(f"GET /admin -> {status} Location {headers.get('location')!r}")
    status, headers, html = client.text("/admin/", token=None)
    if status != 200 or "text/html" not in headers.get("content-type", ""):
        issues.append(f"GET /admin/ -> {status} {headers.get('content-type')}")
    else:
        for marker in (OWNER_TITLE, 'href="app.css"', 'src="app.js"', 'id="login-form"', 'id="stock-table"', 'id="invoice-table"'):
            if marker not in html:
                issues.append(f"/admin/ HTML lacks {marker}")
        if re.search(r"https?://", html):
            issues.append("/admin/ HTML references an external URL")
    status, headers, css = client.text("/admin/app.css", token=None)
    if status != 200 or "css" not in headers.get("content-type", "") or ":focus-visible" not in css:
        issues.append(f"GET /admin/app.css -> {status} {headers.get('content-type')}")
    status, headers, js = client.text("/admin/app.js", token=None)
    if status != 200 or "javascript" not in headers.get("content-type", "") or "function api(" not in js:
        issues.append(f"GET /admin/app.js -> {status} {headers.get('content-type')}")
    status, _, _ = client.request("GET", "/admin/../index.html")
    if status != 404:
        issues.append(f"path traversal GET /admin/../index.html -> {status}, expected 404")
    status, _, _ = client.request("GET", "/admin/nope.js")
    if status != 404:
        issues.append(f"GET /admin/nope.js -> {status}, expected 404")
    return (
        not issues,
        "/admin redirects to /admin/; index.html, app.css and app.js are served with correct types, focus-visible CSS and app.js wiring; no external URLs; traversal blocked"
        if not issues
        else "; ".join(issues),
    )


def _check_order_atomicity(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    target = PRODUCT_IDS[3]
    product = _products_by_id(admin)[target]
    stock0 = product["stock"]
    size = product["sizes"][0] if product["sizes"] else ""
    created: list[int] = []
    try:
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": 3, "note": "atomicity audit stock"})
        if status != 200:
            return False, f"could not stage stock=3: {status}/{_err_code(payload)}"
        overview0 = admin.get("/api/admin/overview")[1]["overview"]
        workers = 5
        barrier = threading.Barrier(workers)
        results: list[tuple[object, object]] = [("error", "not run")] * workers

        def buy(index: int) -> None:
            client = ApiClient(ctx["base_url"])
            try:
                barrier.wait(timeout=5)
                status_one, payload_one = client.post("/api/orders", {"items": [{"product_id": target, "size": size, "qty": 1}], "customer_name": f"Race {index}"}, token=None)
                results[index] = (status_one, payload_one)
            except Exception as error:  # recorded below
                results[index] = ("error", str(error))

        threads = [threading.Thread(target=buy, args=(index,)) for index in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

        statuses = [status_one for status_one, _ in results]
        ok_count = sum(1 for status_one in statuses if status_one == 201)
        conflict_count = sum(1 for status_one, payload_one in results if status_one == 409 and _err_code(payload_one) == "insufficient_stock")
        for status_one, payload_one in results:
            if status_one in (200, 201) and isinstance(payload_one, dict) and isinstance(payload_one.get("invoice"), dict):
                created.append(payload_one["invoice"]["id"])
        stock_after = _products_by_id(admin)[target]["stock"]
        overview_after = admin.get("/api/admin/overview")[1]["overview"]
        created_unique = sorted(set(created))
        if ok_count != 3:
            issues.append(f"{ok_count} of {workers} concurrent single-unit orders succeeded against stock 3 (expected exactly 3)")
        if conflict_count != 2:
            issues.append(f"{conflict_count} losing requests returned 409 insufficient_stock (expected 2)")
        if stock_after != 0:
            issues.append(f"stock after the race is {stock_after}, expected 0{' — oversold' if stock_after < 0 else ''}")
        if len(created_unique) != ok_count:
            issues.append(f"{len(created_unique)} unique invoices for {ok_count} accepted orders")
        if overview_after["paid_invoices"] - overview0["paid_invoices"] != ok_count:
            issues.append(f"paid invoice count grew by {overview_after['paid_invoices'] - overview0['paid_invoices']}, expected {ok_count}")
    finally:
        for invoice_id in sorted(set(created)):
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
        try:
            admin.post(f"/api/admin/products/{target}/stock", {"set": stock0, "note": "atomicity audit restore"})
        except Exception:
            pass
    return (
        not issues,
        f"5 simultaneous single-unit orders for {target} at stock 3 -> {ok_count} invoices created, 2 rejected 409 insufficient_stock, final stock 0, paid count +3 (no oversell)"
        if not issues
        else "; ".join(issues),
    )


def _check_order_idempotency(ctx: dict) -> tuple[bool, str]:
    admin = _login(ctx)
    issues: list[str] = []
    target = PRODUCT_IDS[5]
    product = _products_by_id(admin)[target]
    stock0 = product["stock"]
    size = product["sizes"][0] if product["sizes"] else ""
    price = product["price_paise"]
    created: list[int] = []
    try:
        admin.post(f"/api/admin/products/{target}/stock", {"set": 5, "note": "idempotency audit stock"})
        overview0 = admin.get("/api/admin/overview")[1]["overview"]
        public = ApiClient(ctx["base_url"])
        key1 = "gate-idem-" + uuid.uuid4().hex[:12]
        body1 = {"items": [{"product_id": target, "size": size, "qty": 1}], "idempotency_key": key1, "customer_name": "Idempotency Audit"}
        first_status, first_payload = public.post("/api/orders", body1, token=None)
        invoice1 = first_payload.get("invoice") if isinstance(first_payload, dict) else None
        if first_status != 201 or not isinstance(invoice1, dict):
            return False, f"first order with key -> {first_status}/{_err_code(first_payload)}: {_err_msg(first_payload)}"
        created.append(invoice1["id"])
        repeats = []
        for _ in range(2):
            status_r, payload_r = public.post("/api/orders", body1, token=None)
            repeats.append((status_r, payload_r))
            if status_r in (200, 201) and isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict):
                created.append(payload_r["invoice"]["id"])
        stock_after_seq = _products_by_id(admin)[target]["stock"]
        repeated_ids = sorted({payload_r["invoice"]["id"] for status_r, payload_r in repeats if isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict)})
        if repeated_ids != [invoice1["id"]]:
            numbers = sorted({payload_r["invoice"]["number"] for status_r, payload_r in repeats if isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict)} | {invoice1["number"]})
            issues.append(f"sequential retries with one idempotency key created invoices {numbers} instead of replaying {invoice1['number']}")
        else:
            if any(status_r != 200 or not (isinstance(payload_r, dict) and payload_r.get("replayed") is True) for status_r, payload_r in repeats):
                issues.append("replayed orders are not acknowledged with 200 + replayed=true")
        if stock_after_seq != 4:
            issues.append(f"stock after 1 order + 2 retries is {stock_after_seq}, expected 4")

        # concurrent retry with the same fresh key
        admin.post(f"/api/admin/products/{target}/stock", {"set": 5, "note": "idempotency audit stock 2"})
        key2 = "gate-idemc-" + uuid.uuid4().hex[:12]
        body2 = {"items": [{"product_id": target, "size": size, "qty": 1}], "idempotency_key": key2, "customer_name": "Idempotency Race"}
        barrier = threading.Barrier(2)
        pair: list[tuple[object, object]] = [("error", "not run"), ("error", "not run")]

        def send(index: int) -> None:
            client = ApiClient(ctx["base_url"])
            try:
                barrier.wait(timeout=5)
                pair[index] = client.post("/api/orders", body2, token=None)
            except Exception as error:
                pair[index] = ("error", str(error))

        threads = [threading.Thread(target=send, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
        pair_ids = []
        for status_p, payload_p in pair:
            if status_p in (200, 201) and isinstance(payload_p, dict) and isinstance(payload_p.get("invoice"), dict):
                pair_ids.append(payload_p["invoice"]["id"])
                created.append(payload_p["invoice"]["id"])
        if len(set(pair_ids)) != 1 or len(pair_ids) != 2:
            numbers = sorted({payload_p["invoice"]["number"] for status_p, payload_p in pair if isinstance(payload_p, dict) and isinstance(payload_p.get("invoice"), dict)})
            issues.append(f"two concurrent requests with the same key created {len(set(pair_ids))} invoices ({numbers}); expected one invoice and one replay")
        stock_after_race = _products_by_id(admin)[target]["stock"]
        if stock_after_race != 4:
            issues.append(f"stock after concurrent same-key retries is {stock_after_race}, expected 4")

        key3 = "gate-idem3-" + uuid.uuid4().hex[:12]
        status3, payload3 = public.post("/api/orders", {"items": [{"product_id": target, "size": size, "qty": 1}], "idempotency_key": key3, "customer_name": "New Key"}, token=None)
        if status3 != 201:
            issues.append(f"order with a new key -> {status3}/{_err_code(payload3)}, expected 201")
        elif isinstance(payload3, dict) and isinstance(payload3.get("invoice"), dict):
            created.append(payload3["invoice"]["id"])
        overview = admin.get("/api/admin/overview")[1]["overview"]
        if overview["paid_invoices"] - overview0["paid_invoices"] != 3:
            issues.append(f"paid invoices grew by {overview['paid_invoices'] - overview0['paid_invoices']}, expected 3 (key1, key2, key3)")
        if overview["total_sales_paise"] - overview0["total_sales_paise"] != 3 * price:
            issues.append(f"total sales grew by {overview['total_sales_paise'] - overview0['total_sales_paise']}, expected {3 * price}")
    finally:
        for invoice_id in sorted(set(created)):
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
        try:
            admin.post(f"/api/admin/products/{target}/stock", {"set": stock0, "note": "idempotency audit restore"})
        except Exception:
            pass
    return (
        not issues,
        f"sequential repeats of one key all return the original invoice; two concurrent same-key requests create exactly one invoice and one replay; a new key creates a new invoice; stock and totals reflect 3 real orders only"
        if not issues
        else "; ".join(issues),
    )


def audit_admin(store, dashboard_dir: Path | str = DASHBOARD_DIR, base_url: str = "http://127.0.0.1:8030",
                passcode: str | None = None, include_v2: bool = True) -> dict[str, Check]:
    passcode = passcode if passcode is not None else store.owner_passcode()
    dashboard_dir = Path(dashboard_dir)
    results: dict[str, Check] = {}
    calls = {
        "api_contract": _check_api_contract,
        "auth_guard": _check_auth_guard,
        "stock_control": _check_stock_control,
        "invoice_flow": _check_invoice_flow,
        "money_integrity": _check_money_integrity,
        "sales_overview": _check_sales_overview,
        "persistence": _check_persistence,
        "dashboard_http": _check_dashboard_http,
    }
    ctx = {"base_url": base_url, "passcode": passcode, "store": store, "dashboard_dir": dashboard_dir, "client": ApiClient(base_url)}
    static = audit_dashboard_files(dashboard_dir)
    results["dashboard_ui"] = static["dashboard_ui"]
    results["xss_safe"] = static["xss_safe"]
    for name, fn in calls.items():
        results[name] = _safe_check(name, lambda bound=fn: bound(ctx))
    if include_v2:
        results["order_atomicity"] = _safe_check("order_atomicity", lambda: _check_order_atomicity(ctx))
        results["order_idempotency"] = _safe_check("order_idempotency", lambda: _check_order_idempotency(ctx))
    ordered = {name: results[name] for name in (ADMIN_V2_CHECKS if include_v2 else ADMIN_V1_CHECKS)}
    return ordered
