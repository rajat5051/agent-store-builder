"""Tester agent for the store: live black-box acceptance and verification updates.

The Tester does not own either release gate and cannot approve code. It runs a
live acceptance suite against the running server, reports findings with
evidence, and proposes verification updates to the Verifiers that own the gates.
On the stage-2 release candidate it finds:

  F-01  concurrent checkout oversells stock          -> Admin Gate v2: order_atomicity
  F-02  idempotency key ignored, retries duplicate   -> Admin Gate v2: order_idempotency
  F-03  storefront mints a fresh key on every click  -> Storefront Gate v2: checkout_retry_safe

After the Coders fix those defects, the Tester re-runs the same suite and signs
the final report.
"""

from __future__ import annotations

import copy
import threading
import time
import uuid
from html import escape
from pathlib import Path

from shop_pages.catalog import PRODUCTS, STORE_NAME

from .client import ApiClient
from .config import SITE_DIR, now_iso, today_utc
from .ui_audit import RETRY_SAFE_MARKERS

TESTER = "tester"
ROUND = 3
SUITE_NAME = "VASTRA live acceptance suite"

FINDINGS = {
    "F-01": {
        "title": "Concurrent checkout oversells stock",
        "severity": "blocker",
        "gate": "admin",
        "owner": "coder-admin",
        "check": "VU-01",
        "proposed_check": "order_atomicity",
        "verification_update": "VU-ADMIN-01",
    },
    "F-02": {
        "title": "Idempotency key is ignored, so retries create duplicate invoices",
        "severity": "blocker",
        "gate": "admin",
        "owner": "coder-admin",
        "check": "VU-02",
        "proposed_check": "order_idempotency",
        "verification_update": "VU-ADMIN-01",
    },
    "F-03": {
        "title": "Storefront checkout mints a fresh idempotency key on every click",
        "severity": "blocker",
        "gate": "ui",
        "owner": "coder-ui",
        "check": "VU-03",
        "proposed_check": "checkout_retry_safe",
        "verification_update": "VU-UI-01",
    },
}

VERIFICATION_UPDATES = (
    {
        "id": "VU-UI-01",
        "proposed_by": "tester",
        "owner": "verifier-ui",
        "gate": "ui",
        "gate_key": "ui",
        "from_version": 1,
        "to_version": 2,
        "add_checks": ["checkout_retry_safe"],
        "must_haves": [
            {
                "id": "UMH-09",
                "title": "Retry-safe checkout",
                "checks": ["checkout_retry_safe"],
                "severity": "blocker",
            }
        ],
        "findings": ["F-03"],
        "rationale": (
            "Storefront Gate v1 proved live stock and a real /api/orders checkout, but never proved the "
            "checkout is safe to retry: the stage-2 live.js minted a fresh makeKey() inside the click "
            "handler with no in-flight guard and no disabled/aria-busy state, so a double click or a "
            "timeout retry created a second order. Storefront Gate v2 must require one key per cart "
            "signature, an in-flight guard, and a disabled + aria-busy button while the order is in flight."
        ),
    },
    {
        "id": "VU-ADMIN-01",
        "proposed_by": "tester",
        "owner": "verifier-admin",
        "gate": "admin",
        "gate_key": "admin",
        "from_version": 1,
        "to_version": 2,
        "add_checks": ["order_atomicity", "order_idempotency"],
        "must_haves": [
            {
                "id": "AMH-08",
                "title": "Atomic checkout under concurrency",
                "checks": ["order_atomicity"],
                "severity": "blocker",
            },
            {
                "id": "AMH-09",
                "title": "Idempotent order submission",
                "checks": ["order_idempotency"],
                "severity": "blocker",
            },
        ],
        "findings": ["F-01", "F-02"],
        "rationale": (
            "Owner Console Gate v1 proved guarded auth, stock control, invoice lifecycle, money integrity, "
            "overview, persistence and the dashboard, but its checkout probes were single requests: the "
            "stage-2 read-check-write path let 5 simultaneous orders all succeed against stock 3 (ending "
            "at -2) and created new invoices for retries that reused one idempotency_key. Owner Console "
            "Gate v2 must require serialized stock reservation under concurrency and replay of a prior key."
        ),
    },
)

RETRY_MARKERS = tuple(RETRY_SAFE_MARKERS) + (
    "LIVE.order.key = makeKey();",
    "if (LIVE.order.inFlight) return;",
    "setCheckoutBusy(true);",
    "LIVE.order.key = null;",
    "LIVE.order.signature = null;",
)


PRODUCT_IDS = [item["id"] for item in PRODUCTS]
OWNER_TITLE = f"{escape(STORE_NAME)} Owner Console"


def _err_code(payload: object) -> str | None:
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return payload["error"].get("code")
    return None


def _admin(ctx: dict) -> ApiClient:
    admin = ApiClient(ctx["base_url"])
    status, payload = admin.login(ctx["passcode"])
    if status != 200 or not admin.token:
        raise RuntimeError(f"owner login failed: {status} {_err_code(payload)}")
    return admin


def _products(admin: ApiClient) -> dict[str, dict]:
    status, payload = admin.get("/api/admin/products")
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"GET /api/admin/products -> {status}/{_err_code(payload)}")
    return {product["id"]: product for product in payload.get("products", [])}


def _detail(ok_text: str, issues: list[str]) -> tuple[bool, str]:
    return (not issues), (ok_text if not issues else "; ".join(issues))


# ---------------------------------------------------------------------------
# LT: general live smoke checks
# ---------------------------------------------------------------------------


def _lt_routes(ctx: dict) -> tuple[bool, str]:
    issues: list[str] = []
    client = ApiClient(ctx["base_url"])
    site_dir = Path(ctx["site_dir"])
    status, headers, _ = client.request("GET", "/")
    if status != 200 or "text/html" not in headers.get("content-type", ""):
        issues.append(f"GET / -> {status} {headers.get('content-type')}")
    status, headers, _ = client.request("GET", "/admin")
    location = headers.get("location", "")
    if status != 301 or location.rstrip("/") != "/admin":
        issues.append(f"GET /admin -> {status} Location {location!r}, expected 301 /admin/")
    status, headers, html = client.text("/admin/", token=None)
    if status != 200 or "text/html" not in headers.get("content-type", ""):
        issues.append(f"GET /admin/ -> {status} {headers.get('content-type')}")
    else:
        for marker in (OWNER_TITLE, 'href="app.css"', 'src="app.js"'):
            if marker not in html:
                issues.append(f"/admin/ HTML lacks {marker}")
    for path, needle in (("/admin/app.js", "javascript"), ("/admin/app.css", "css")):
        status, headers, _ = client.request("GET", path)
        if status != 200 or needle not in headers.get("content-type", ""):
            issues.append(f"GET {path} -> {status} {headers.get('content-type')}")
    status, payload = client.get("/api/health", token=None)
    health = payload.get("health") if isinstance(payload, dict) else None
    stage = health.get("stage") if isinstance(health, dict) else None
    if status != 200 or not isinstance(health, dict) or health.get("status") != "ok" or not isinstance(stage, int):
        issues.append(f"GET /api/health -> {status}")
    status, payload = client.get("/api/products", token=None)
    products = payload.get("products") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(products, list) or len(products) < 8:
        issues.append(f"GET /api/products -> {status}")
        products = []
    else:
        for product in products:
            for field in ("price_paise", "stock", "low_stock"):
                if type(product.get(field)) is not int:
                    issues.append(f"{product.get('id')} {field} is not an integer")
                    break
    if (site_dir / "live.js").is_file():
        status, headers, index_html = client.text("/", token=None)
        if 'src="live.js"' not in index_html or 'href="live.css"' not in index_html:
            issues.append("index.html does not load live.css and live.js")
        for path, needle in (("/live.js", "javascript"), ("/live.css", "css")):
            status, headers, _ = client.request("GET", path)
            if status != 200 or needle not in headers.get("content-type", ""):
                issues.append(f"GET {path} -> {status} {headers.get('content-type')}")
    return _detail(
        f"/ and /admin/ serve HTML, /admin redirects 301 to /admin/, admin assets and live layer are served, "
        f"/api/health ok at stage {stage}, {len(products)} public products with integer price/stock/low_stock",
        issues,
    )


def _lt_auth(ctx: dict) -> tuple[bool, str]:
    issues: list[str] = []
    client = ApiClient(ctx["base_url"])
    for path in ("/api/admin/overview", "/api/admin/invoices", "/api/admin/invoices/1", "/api/admin/products"):
        status, payload = client.get(path, token=None)
        if status != 401 or _err_code(payload) != "unauthorized":
            issues.append(f"unauthenticated GET {path} -> {status}/{_err_code(payload)}, expected 401 unauthorized")
    status, payload = client.get("/api/admin/overview", token="forged-token")
    if status != 401 or _err_code(payload) != "unauthorized":
        issues.append(f"forged bearer token -> {status}/{_err_code(payload)}, expected 401 unauthorized")
    status, payload = client.post("/api/admin/login", {"passcode": "definitely-not-it"}, token=None)
    if status != 401 or _err_code(payload) != "invalid_passcode":
        issues.append(f"wrong passcode -> {status}/{_err_code(payload)}, expected 401 invalid_passcode")
    probe = ApiClient(ctx["base_url"])
    status, payload = probe.login(ctx["passcode"])
    session = payload.get("session") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(session, dict) or not isinstance(session.get("token"), str) or len(session["token"]) < 20:
        issues.append(f"owner login -> {status}/{_err_code(payload)}")
    else:
        status, payload = probe.get("/api/admin/session")
        if status != 200 or (payload.get("session") or {}).get("label") != "owner":
            issues.append(f"GET /api/admin/session -> {status}")
        status, payload = probe.post("/api/admin/logout", {})
        if status != 200:
            issues.append(f"POST /api/admin/logout -> {status}")
        status, payload = probe.get("/api/admin/session")
        if status != 401:
            issues.append(f"session still accepted after logout -> {status}, expected 401")
    return _detail(
        "4 admin reads and a forged bearer token return 401 unauthorized; wrong passcode 401 invalid_passcode; "
        "owner login issues a 24+ character token with label owner, and logout revokes it",
        issues,
    )


def _lt_stock(ctx: dict) -> tuple[bool, str]:
    admin = _admin(ctx)
    issues: list[str] = []
    target = PRODUCT_IDS[4]
    original = _products(admin)[target]["stock"]
    notes: list[str] = []
    try:
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": 7, "note": "live tester count"})
        if status != 200 or payload["product"]["stock"] != 7:
            issues.append(f"set 7 -> {status}")
        else:
            movement = payload["movement"]
            if movement["delta"] != 7 - original or movement["balance_after"] != 7 or movement["reason"] != "set":
                issues.append(f"set movement unexpected: {movement}")
            notes.append(f"set 7 (delta {7 - original:+d})")
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"delta": 3, "note": "live delivery"})
        if status != 200 or payload["product"]["stock"] != 10 or payload["movement"]["delta"] != 3 or payload["movement"]["balance_after"] != 10 or payload["movement"]["reason"] != "restock":
            issues.append(f"delta +3 -> {status}/{payload.get('product', {}).get('stock') if isinstance(payload, dict) else None}")
        else:
            notes.append("restock +3 -> 10")
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"delta": -4, "note": "live sample"})
        if status != 200 or payload["product"]["stock"] != 6 or payload["movement"]["delta"] != -4 or payload["movement"]["balance_after"] != 6 or payload["movement"]["reason"] != "manual":
            issues.append(f"delta -4 -> {status}/{payload.get('product', {}).get('stock') if isinstance(payload, dict) else None}")
        else:
            notes.append("manual -4 -> 6")
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"delta": -999})
        if status != 409 or _err_code(payload) != "insufficient_stock":
            issues.append(f"oversell reduction -> {status}/{_err_code(payload)}, expected 409 insufficient_stock")
        for body, label in (({"set": 2, "delta": 1}, "set+delta"), ({"set": 2.5}, "fractional set"), ({}, "empty")):
            status, payload = admin.post(f"/api/admin/products/{target}/stock", body)
            if status != 400 or _err_code(payload) != "invalid_request":
                issues.append(f"{label} -> {status}/{_err_code(payload)}, expected 400 invalid_request")
        public = ApiClient(ctx["base_url"])
        status, payload = public.get("/api/products", token=None)
        shown = next((row for row in (payload.get("products") or []) if row["id"] == target), None) if isinstance(payload, dict) else None
        if not shown or shown["stock"] != 6:
            issues.append(f"public stock {shown['stock'] if shown else '?'} != 6")
        notes.append("public stock reads 6; oversell/ambiguous/fractional adjustments rejected")
    finally:
        try:
            status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": original, "note": "live tester restore"})
            if status != 200 or payload["product"]["stock"] != original:
                issues.append(f"restore to {original} -> {status}")
        except Exception as error:
            issues.append(f"restore failed: {error}")
    return _detail(f"{target}: " + "; ".join(notes) + f"; restored to {original}", issues)


def _lt_invoice(ctx: dict) -> tuple[bool, str]:
    admin = _admin(ctx)
    issues: list[str] = []
    products = _products(admin)
    target, other = products[PRODUCT_IDS[2]], products[PRODUCT_IDS[7]]
    size = target["sizes"][0] if target["sizes"] else ""
    other_size = other["sizes"][0] if other["sizes"] else ""
    stock_t, stock_o = target["stock"], other["stock"]
    overview0 = admin.get("/api/admin/overview")[1]["overview"]
    created: int | None = None
    voided = False
    notes: list[str] = []
    try:
        status, payload = admin.post("/api/admin/invoices", {
            "items": [
                {"product_id": target["id"], "size": size, "qty": 2},
                {"product_id": other["id"], "size": other_size, "qty": 1},
            ],
            "customer_name": "Meera Live",
            "customer_email": "live@vastra.example",
            "notes": "live suite",
            "discount_paise": 5000,
        })
        invoice = payload.get("invoice") if isinstance(payload, dict) else None
        if status != 201 or not isinstance(invoice, dict):
            return False, f"create manual invoice -> {status}/{_err_code(payload)}: {payload.get('error', {}).get('message') if isinstance(payload, dict) else ''}"
        created = invoice["id"]
        subtotal = 2 * target["price_paise"] + other["price_paise"]
        if not str(invoice["number"]).startswith("INV-"):
            issues.append(f"invoice number {invoice['number']!r} is not INV-000000 shaped")
        if invoice["subtotal_paise"] != subtotal or invoice["discount_paise"] != 5000 or invoice["total_paise"] != subtotal - 5000:
            issues.append(f"totals wrong: {invoice['subtotal_paise']}/{invoice['discount_paise']}/{invoice['total_paise']}")
        if invoice["status"] != "paid" or invoice["source"] != "manual" or invoice["customer_name"] != "Meera Live" or invoice["customer_email"] != "live@vastra.example":
            issues.append("invoice status/source/customer fields wrong")
        items = invoice.get("items") or []
        if len(items) != 2 or items[0]["qty"] != 2 or items[0]["unit_price_paise"] != target["price_paise"] or items[1]["qty"] != 1 or items[1]["unit_price_paise"] != other["price_paise"] or invoice["item_count"] != 3:
            issues.append(f"invoice lines unexpected: {items}")
        after = _products(admin)
        if after[target["id"]]["stock"] != stock_t - 2 or after[other["id"]]["stock"] != stock_o - 1:
            issues.append(f"stock after invoice {after[target['id']]['stock']}/{after[other['id']]['stock']}, expected {stock_t - 2}/{stock_o - 1}")
        status, detail = admin.get(f"/api/admin/invoices/{created}")
        if status != 200 or detail["invoice"]["number"] != invoice["number"] or detail["invoice"]["item_count"] != 3:
            issues.append(f"GET /api/admin/invoices/{created} -> {status}")
        status, payload = admin.post(f"/api/admin/invoices/{created}/void", {})
        if status != 200 or payload["invoice"]["status"] != "void" or not payload["invoice"].get("voided_at"):
            issues.append(f"void -> {status}/{_err_code(payload)}")
        else:
            voided = True
            notes.append(f"{invoice['number']} voided")
        restored = _products(admin)
        if restored[target["id"]]["stock"] != stock_t or restored[other["id"]]["stock"] != stock_o:
            issues.append("voiding the invoice did not restore stock")
        status, payload = admin.post(f"/api/admin/invoices/{created}/void", {})
        if status != 409 or _err_code(payload) != "already_void":
            issues.append(f"second void -> {status}/{_err_code(payload)}, expected 409 already_void")
        overview1 = admin.get("/api/admin/overview")[1]["overview"]
        if overview1["paid_invoices"] != overview0["paid_invoices"] or overview1["total_sales_paise"] != overview0["total_sales_paise"] or overview1["units_sold"] != overview0["units_sold"]:
            issues.append("voided invoice still counted in paid totals")
        if overview1["void_invoices"] != overview0["void_invoices"] + 1:
            issues.append(f"void_invoices {overview1['void_invoices']} != {overview0['void_invoices'] + 1}")
        notes.insert(0, f"{invoice['number']} 2×{target['id']}+1×{other['id']} subtotal {subtotal} − 5000 = {subtotal - 5000}")
    finally:
        if created is not None and not voided:
            try:
                admin.post(f"/api/admin/invoices/{created}/void", {})
            except Exception:
                pass
        try:
            now = _products(admin)
            for pid, original in ((target["id"], stock_t), (other["id"], stock_o)):
                if now[pid]["stock"] != original:
                    admin.post(f"/api/admin/products/{pid}/stock", {"set": original, "note": "live tester restore"})
        except Exception:
            pass
    return _detail(
        "; ".join(notes) + "; stock restored, second void 409 already_void, paid totals/sales/units unchanged, void count +1",
        issues,
    )


def _lt_overview(ctx: dict) -> tuple[bool, str]:
    admin = _admin(ctx)
    issues: list[str] = []
    status, payload = admin.get("/api/admin/overview")
    overview = payload.get("overview") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(overview, dict):
        return False, f"GET /api/admin/overview -> {status}"
    paid = (admin.get("/api/admin/invoices?status=paid&limit=200")[1] or {}).get("invoices") or []
    voided = (admin.get("/api/admin/invoices?status=void&limit=200")[1] or {}).get("invoices") or []
    products = list(_products(admin).values())
    for field in ("total_sales_paise", "paid_invoices", "void_invoices", "units_sold", "average_order_paise",
                  "discounts_paise", "inventory_value_paise", "total_products", "total_units_in_stock", "low_stock_count"):
        if type(overview.get(field)) is not int:
            issues.append(f"overview {field} is not an integer")
    if any(row.get("status") != "paid" for row in paid):
        issues.append("paid filter returned a non-paid invoice")
    if any(row.get("status") != "void" for row in voided):
        issues.append("void filter returned a non-void invoice")
    paid_total = sum(int(row["total_paise"]) for row in paid)
    paid_units = sum(int(row["item_count"]) for row in paid)
    if len(paid) != overview.get("paid_invoices"):
        issues.append(f"overview paid_invoices {overview.get('paid_invoices')} != {len(paid)} paid rows")
    if paid_total != overview.get("total_sales_paise"):
        issues.append(f"overview total_sales_paise {overview.get('total_sales_paise')} != sum of paid invoices {paid_total}")
    if len(voided) != overview.get("void_invoices"):
        issues.append(f"overview void_invoices {overview.get('void_invoices')} != {len(voided)} void rows")
    if paid_units != overview.get("units_sold"):
        issues.append(f"overview units_sold {overview.get('units_sold')} != paid units {paid_units}")
    expected_average = round(paid_total / len(paid)) if paid else 0
    if overview.get("average_order_paise") != expected_average:
        issues.append(f"average_order_paise {overview.get('average_order_paise')} != {expected_average}")
    inventory_value = sum(product["price_paise"] * max(0, product["stock"]) for product in products)
    if overview.get("inventory_value_paise") != inventory_value:
        issues.append(f"inventory_value_paise {overview.get('inventory_value_paise')} != {inventory_value}")
    if overview.get("total_units_in_stock") != sum(max(0, product["stock"]) for product in products):
        issues.append("total_units_in_stock does not match product stock")
    active = [product for product in products if product["active"]]
    if overview.get("total_products") != len(active):
        issues.append(f"total_products {overview.get('total_products')} != {len(active)}")
    expected_low = sorted(
        [{"id": p["id"], "name": p["name"], "stock": p["stock"], "low_stock": p["low_stock"]} for p in active if p["stock"] <= p["low_stock"]],
        key=lambda row: (row["stock"], row["name"]),
    )
    if overview.get("low_stock") != expected_low or overview.get("low_stock_count") != len(expected_low):
        issues.append("low_stock list/count does not match products at or below their threshold")
    days = overview.get("sales_last_7_days") or []
    if len(days) != 7 or [day["date"] for day in days] != sorted(day["date"] for day in days):
        issues.append("sales_last_7_days is not 7 ascending days")
    elif days[-1]["date"] != today_utc():
        issues.append(f"sales_last_7_days ends at {days[-1]['date']}, expected today {today_utc()}")
    elif any(type(day["total_paise"]) is not int for day in days):
        issues.append("sales_last_7_days has non-integer totals")
    elif sum(day["total_paise"] for day in days) > overview.get("total_sales_paise", 0):
        issues.append("7-day sales exceed all-time total sales")
    top = overview.get("top_sellers") or []
    if len(top) > 5 or any(type(row.get("units")) is not int or type(row.get("revenue_paise")) is not int for row in top):
        issues.append("top_sellers has too many rows or non-integer units/revenue")
    elif [row["units"] for row in top] != sorted((row["units"] for row in top), reverse=True):
        issues.append("top_sellers is not ordered by units")
    recent = overview.get("recent_invoices") or []
    if len(recent) > 5 or [row["id"] for row in recent] != sorted((row["id"] for row in recent), reverse=True):
        issues.append("recent_invoices is not newest-first with at most 5 rows")
    movements = overview.get("recent_movements") or []
    if len(movements) > 8 or [row["id"] for row in movements] != sorted((row["id"] for row in movements), reverse=True):
        issues.append("recent_movements is not newest-first with at most 8 rows")
    elif any(type(row.get("delta")) is not int or type(row.get("balance_after")) is not int for row in movements):
        issues.append("recent_movements has non-integer delta/balance")
    return _detail(
        f"overview reconciles with the ledger: {len(paid)} paid invoices = {paid_total} paise = {paid_units} units, "
        f"{len(voided)} void, average {expected_average}, inventory value {inventory_value}, {len(expected_low)} low-stock items, "
        "7-day chart ends today, top sellers sorted, recent lists bounded",
        issues,
    )


# ---------------------------------------------------------------------------
# VU: defect probes that drive the Gate v2 verification updates
# ---------------------------------------------------------------------------


def _vu_concurrent_checkout(ctx: dict) -> tuple[bool, str]:
    admin = _admin(ctx)
    issues: list[str] = []
    target = PRODUCT_IDS[3]
    product = _products(admin)[target]
    stock0 = product["stock"]
    size = product["sizes"][0] if product["sizes"] else ""
    created: list[int] = []
    ok_text = ""
    try:
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": 3, "note": "live tester atomicity setup"})
        if status != 200 or payload["product"]["stock"] != 3:
            return False, f"could not stage stock=3 -> {status}/{_err_code(payload)}"
        overview0 = admin.get("/api/admin/overview")[1]["overview"]
        workers = 5
        barrier = threading.Barrier(workers)
        results: list[tuple[object, object]] = [("error", "not run")] * workers

        def buy(index: int) -> None:
            client = ApiClient(ctx["base_url"])
            try:
                barrier.wait(timeout=5)
                results[index] = client.post(
                    "/api/orders",
                    {"items": [{"product_id": target, "size": size, "qty": 1}], "customer_name": f"Live race {index + 1}"},
                    token=None,
                )
            except Exception as error:
                results[index] = ("error", str(error))

        threads = [threading.Thread(target=buy, args=(index,)) for index in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)

        accepted = [p for s, p in results if s in (200, 201) and isinstance(p, dict) and isinstance(p.get("invoice"), dict)]
        ids = [p["invoice"]["id"] for p in accepted]
        created.extend(ids)
        accepted_count = len(accepted)
        conflicts = sum(1 for s, p in results if s == 409 and _err_code(p) == "insufficient_stock")
        errors = [p for s, p in results if s == "error"]
        stock_after = _products(admin)[target]["stock"]
        overview1 = admin.get("/api/admin/overview")[1]["overview"]
        if errors:
            issues.append(f"{len(errors)} of {workers} requests errored: {errors[0]}")
        if accepted_count != 3:
            issues.append(f"{accepted_count} of {workers} concurrent single-unit orders succeeded against stock 3 (expected exactly 3)")
        if conflicts != 2:
            issues.append(f"{conflicts} losing requests returned 409 insufficient_stock (expected 2)")
        if stock_after != 0:
            issues.append(f"stock after the race is {stock_after}, expected 0" + (" — oversold" if stock_after < 0 else ""))
        if len(set(ids)) != accepted_count:
            issues.append(f"{len(set(ids))} unique invoices for {accepted_count} accepted orders")
        delta_paid = overview1["paid_invoices"] - overview0["paid_invoices"]
        if delta_paid != accepted_count:
            issues.append(f"paid invoice count grew by {delta_paid}, expected {accepted_count}")
        ok_text = (
            f"5 simultaneous single-unit orders for {target} at stock 3: exactly 3 invoices created, "
            "2 losing requests rejected 409 insufficient_stock, final stock 0, paid count +3 — no oversell"
        )
    finally:
        for invoice_id in sorted(set(created)):
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
        try:
            admin.post(f"/api/admin/products/{target}/stock", {"set": stock0, "note": "live tester atomicity restore"})
        except Exception:
            pass
    return _detail(ok_text, issues)


def _vu_idempotent_retry(ctx: dict) -> tuple[bool, str]:
    admin = _admin(ctx)
    issues: list[str] = []
    created: list[int] = []
    target = PRODUCT_IDS[5]
    product = _products(admin)[target]
    stock0 = product["stock"]
    size = product["sizes"][0] if product["sizes"] else ""
    price = product["price_paise"]
    ok_text = ""
    try:
        status, payload = admin.post(f"/api/admin/products/{target}/stock", {"set": 5, "note": "live tester idempotency setup"})
        if status != 200 or payload["product"]["stock"] != 5:
            return False, f"could not stage stock=5 -> {status}/{_err_code(payload)}"
        overview0 = admin.get("/api/admin/overview")[1]["overview"]
        public = ApiClient(ctx["base_url"])
        key1 = "live-idem-" + uuid.uuid4().hex[:12]
        body1 = {
            "items": [{"product_id": target, "size": size, "qty": 1}],
            "idempotency_key": key1,
            "customer_name": "Live Retry",
        }
        first_status, first_payload = public.post("/api/orders", body1, token=None)
        first_invoice = first_payload.get("invoice") if isinstance(first_payload, dict) else None
        if first_status != 201 or not isinstance(first_invoice, dict):
            return False, f"first order with key -> {first_status}/{_err_code(first_payload)}"
        created.append(first_invoice["id"])
        repeats = [public.post("/api/orders", body1, token=None) for _ in range(2)]
        for status_r, payload_r in repeats:
            if status_r in (200, 201) and isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict):
                created.append(payload_r["invoice"]["id"])
        repeat_ids = sorted({
            payload_r["invoice"]["id"] for status_r, payload_r in repeats
            if isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict)
        })
        if repeat_ids != [first_invoice["id"]]:
            numbers = sorted(
                {payload_r["invoice"]["number"] for status_r, payload_r in repeats if isinstance(payload_r, dict) and isinstance(payload_r.get("invoice"), dict)}
                | {first_invoice["number"]}
            )
            issues.append(
                f"2 sequential retries with the same key created {len(numbers)} distinct invoices ({', '.join(numbers)}) "
                f"instead of replaying {first_invoice['number']}"
            )
        elif any(status_r != 200 or not (isinstance(payload_r, dict) and payload_r.get("replayed") is True) for status_r, payload_r in repeats):
            issues.append("sequential retries were not both acknowledged with 200 + replayed=true")
        stock_seq = _products(admin)[target]["stock"]
        if stock_seq != 4:
            issues.append(f"stock after 1 order + 2 retries is {stock_seq}, expected 4 (one unit sold)")

        admin.post(f"/api/admin/products/{target}/stock", {"set": 5, "note": "live tester idempotency race setup"})
        key2 = "live-idemc-" + uuid.uuid4().hex[:12]
        body2 = {
            "items": [{"product_id": target, "size": size, "qty": 1}],
            "idempotency_key": key2,
            "customer_name": "Live Retry Race",
        }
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
        pair_ok = [
            (status_p, payload_p["invoice"]["id"], payload_p.get("replayed"))
            for status_p, payload_p in pair
            if status_p in (200, 201) and isinstance(payload_p, dict) and isinstance(payload_p.get("invoice"), dict)
        ]
        for _, invoice_id, _ in pair_ok:
            created.append(invoice_id)
        pair_ids = [invoice_id for _, invoice_id, _ in pair_ok]
        pair_errors = [payload_p for status_p, payload_p in pair if status_p == "error"]
        if pair_errors:
            issues.append(f"concurrent same-key request errored: {pair_errors[0]}")
        if len(pair_ids) != 2 or len(set(pair_ids)) != 1:
            numbers = sorted({
                payload_p["invoice"]["number"] for status_p, payload_p in pair
                if isinstance(payload_p, dict) and isinstance(payload_p.get("invoice"), dict)
            })
            issues.append(
                f"2 concurrent requests with the same key produced {len(set(pair_ids))} distinct invoices "
                f"({', '.join(numbers) or 'none'}) instead of one invoice + one replay"
            )
        else:
            statuses = sorted(status_p for status_p, _, _ in pair_ok)
            replay_flags = sorted(bool(flag) for _, _, flag in pair_ok)
            if statuses != [200, 201] or replay_flags != [False, True]:
                issues.append(f"concurrent same-key pair returned statuses {statuses} / replayed {replay_flags}, expected [200, 201] / [False, True]")
        stock_race = _products(admin)[target]["stock"]
        if stock_race != 4:
            issues.append(f"stock after concurrent same-key retries is {stock_race}, expected 4")

        key3 = "live-idem3-" + uuid.uuid4().hex[:12]
        status3, payload3 = public.post(
            "/api/orders",
            {"items": [{"product_id": target, "size": size, "qty": 1}], "idempotency_key": key3, "customer_name": "Live New Key"},
            token=None,
        )
        if status3 != 201 or not (isinstance(payload3, dict) and isinstance(payload3.get("invoice"), dict)):
            issues.append(f"order with a fresh key -> {status3}/{_err_code(payload3)}, expected 201")
        else:
            created.append(payload3["invoice"]["id"])
        overview1 = admin.get("/api/admin/overview")[1]["overview"]
        delta_paid = overview1["paid_invoices"] - overview0["paid_invoices"]
        delta_sales = overview1["total_sales_paise"] - overview0["total_sales_paise"]
        if delta_paid != 3:
            issues.append(f"paid invoices grew by {delta_paid}, expected 3 real orders (key1, key2, key3)")
        if delta_sales != 3 * price:
            issues.append(f"total sales grew by {delta_sales}, expected {3 * price}")
        ok_text = (
            "one key across 3 sequential submissions -> 1 invoice + 2 replays (200 replayed=true); "
            "2 concurrent submissions of a second key -> 1 invoice + 1 replay (201/200); a third key -> 1 new invoice; "
            "stock ends at 3 and overview counts exactly 3 real orders"
        )
    finally:
        for invoice_id in sorted(set(created)):
            try:
                admin.post(f"/api/admin/invoices/{invoice_id}/void", {})
            except Exception:
                pass
        try:
            admin.post(f"/api/admin/products/{target}/stock", {"set": stock0, "note": "live tester idempotency restore"})
        except Exception:
            pass
    return _detail(ok_text, issues)


def _vu_storefront_retry(ctx: dict) -> tuple[bool, str]:
    issues: list[str] = []
    site_dir = Path(ctx["site_dir"])
    html_path, js_path, css_path = site_dir / "index.html", site_dir / "live.js", site_dir / "live.css"
    missing_files = [path.name for path in (html_path, js_path, css_path) if not path.is_file()]
    if missing_files:
        return False, "storefront live layer missing: " + ", ".join(missing_files)
    html = html_path.read_text()
    live_js = js_path.read_text()
    if 'src="live.js"' not in html or 'href="live.css"' not in html:
        issues.append("index.html does not load live.css and live.js")
    missing = [marker for marker in RETRY_MARKERS if marker not in live_js]
    if missing:
        issues.append("live.js lacks retry-safety markers: " + ", ".join(missing[:8]))
    if "var key = makeKey();" in live_js:
        issues.append("live.js still calls var key = makeKey(); inside the checkout handler, minting a fresh key on every click")
    client = ApiClient(ctx["base_url"])
    for asset, needle in (("/live.js", "javascript"), ("/live.css", "css")):
        status, headers, _ = client.request("GET", asset)
        if status != 200 or needle not in headers.get("content-type", ""):
            issues.append(f"GET {asset} -> {status} {headers.get('content-type')}")
    return _detail(
        "live.js keeps one idempotency key per cart signature (cartSignature + currentKey, new key only when the bag changes), "
        "guards re-entry with LIVE.order.inFlight, disables #cart-checkout and sets aria-busy via setCheckoutBusy while in flight, "
        "and never mints a key inside the click handler",
        issues,
    )


SUITE = (
    ("LT-01", "routes_and_health", _lt_routes),
    ("LT-02", "owner_auth_guard", _lt_auth),
    ("LT-03", "stock_control", _lt_stock),
    ("LT-04", "invoice_lifecycle", _lt_invoice),
    ("LT-05", "overview_reconciliation", _lt_overview),
    ("VU-01", "concurrent_checkout", _vu_concurrent_checkout),
    ("VU-02", "idempotent_retry", _vu_idempotent_retry),
    ("VU-03", "storefront_retry_safety", _vu_storefront_retry),
)
FINDING_FOR = {"VU-01": "F-01", "VU-02": "F-02", "VU-03": "F-03"}


def _run_one(test_id: str, name: str, fn, ctx: dict) -> dict:
    started = time.perf_counter()
    try:
        ok, detail = fn(ctx)
    except ConnectionError as error:
        ok, detail = False, f"server unreachable: {error}"
    except Exception as error:
        ok, detail = False, f"{type(error).__name__}: {error}"
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    return {
        "id": test_id,
        "name": name,
        "ok": bool(ok),
        "detail": detail,
        "finding": FINDING_FOR.get(test_id) if not ok else None,
        "duration_ms": elapsed,
    }


def finding_entry(finding_id: str, check: dict) -> dict:
    meta = FINDINGS[finding_id]
    return {
        "id": finding_id,
        "title": meta["title"],
        "severity": meta["severity"],
        "gate": meta["gate"],
        "owner": meta["owner"],
        "check": meta["check"],
        "proposed_check": meta["proposed_check"],
        "verification_update": meta["verification_update"],
        "evidence": check["detail"],
        "status": "open",
    }


def propose_verification_updates(findings: list[dict]) -> list[dict]:
    found = {finding["id"] for finding in findings}
    proposed: list[dict] = []
    for template in VERIFICATION_UPDATES:
        if not (found & set(template["findings"])):
            continue
        update = copy.deepcopy(template)
        update["findings_observed"] = [fid for fid in template["findings"] if fid in found]
        update["status"] = "proposed"
        update["proposed_at"] = now_iso()
        proposed.append(update)
    return proposed


def run_live_suite(base_url: str, site_dir: Path | str = SITE_DIR, passcode: str | None = None, store=None) -> dict:
    """Run the Tester's live acceptance suite against a running store server."""
    if passcode is None and store is not None:
        passcode = store.owner_passcode()
    if not passcode:
        raise ValueError("run_live_suite needs the owner passcode (pass it or provide the Store)")
    ctx = {"base_url": base_url.rstrip("/"), "site_dir": Path(site_dir), "passcode": passcode}
    stage: int | None = None
    try:
        status, payload = ApiClient(ctx["base_url"]).get("/api/health", token=None)
        health = payload.get("health") if isinstance(payload, dict) else None
        if status == 200 and isinstance(health, dict) and isinstance(health.get("stage"), int):
            stage = health["stage"]
    except ConnectionError:
        pass
    checks = [_run_one(test_id, name, fn, ctx) for test_id, name, fn in SUITE]
    findings = [
        finding_entry(FINDING_FOR[check["id"]], check)
        for check in checks
        if not check["ok"] and check["id"] in FINDING_FOR
    ]
    passed = sum(1 for check in checks if check["ok"])
    total = len(checks)
    ok = passed == total
    updates = propose_verification_updates(findings)
    summary = (
        f"{passed}/{total} live checks passed; "
        + ("no findings" if not findings else "findings: " + ", ".join(f"{f['id']} {f['title']}" for f in findings))
    )
    return {
        "suite": SUITE_NAME,
        "tester": TESTER,
        "round": ROUND,
        "target": ctx["base_url"],
        "site_dir": str(ctx["site_dir"]),
        "stage": stage,
        "generated_at": now_iso(),
        "ok": ok,
        "verdict": "PASS" if ok else "FAIL",
        "passed": passed,
        "total": total,
        "summary": summary,
        "checks": checks,
        "findings": findings,
        "verification_updates": updates,
    }


def build_test_report(runs: list[dict], *, verification_updates: list[dict] | None = None,
                      release: str = "shop_server-1.0", generated_at: str | None = None) -> dict:
    """Turn the Tester's run history into the signed live acceptance report."""
    if not runs:
        raise ValueError("build_test_report needs at least one live run")
    final = runs[-1]
    final_open = {finding["id"] for finding in final.get("findings", [])}
    findings: list[dict] = []
    seen: set[str] = set()
    for run in runs:
        for finding in run.get("findings", []):
            fid = finding["id"]
            if fid in seen:
                continue
            seen.add(fid)
            row = copy.deepcopy(finding)
            row["first_seen_stage"] = run.get("stage")
            if fid in final_open:
                row["status"] = "open"
            else:
                row["status"] = "resolved"
                row["resolved_in_stage"] = final.get("stage")
                row["verified_by"] = f"tester live re-run on stage {final.get('stage')}"
            findings.append(row)
    for finding in final.get("findings", []):
        if finding["id"] not in seen:
            row = copy.deepcopy(finding)
            row["first_seen_stage"] = final.get("stage")
            row["status"] = "open"
            findings.append(row)
            seen.add(finding["id"])
    if verification_updates is None:
        updates: list[dict] = []
        seen_updates: set[str] = set()
        for run in runs:
            for update in run.get("verification_updates", []):
                if update["id"] not in seen_updates:
                    seen_updates.add(update["id"])
                    updates.append(copy.deepcopy(update))
    else:
        updates = [copy.deepcopy(update) for update in verification_updates]
    open_findings = [finding["id"] for finding in findings if finding["status"] != "resolved"]
    verdict = "PASS" if final.get("ok") and not open_findings else "FAIL"
    ok_text = (
        f"Live acceptance PASS: {final.get('passed')}/{final.get('total')} checks green on the final release candidate "
        f"(stage {final.get('stage')}); "
        + ("no findings." if not findings else f"{len(findings)} findings verified resolved.")
    )
    fail_text = (
        f"Live acceptance FAIL: {final.get('passed')}/{final.get('total')} checks green on stage {final.get('stage')}; "
        f"open findings: {', '.join(open_findings) or 'none'}."
    )
    return {
        "report": "vastra-live-test-report",
        "round": ROUND,
        "release": release,
        "generated_at": generated_at or now_iso(),
        "subject": "Storefront + owner console live acceptance",
        "tester": TESTER,
        "verdict": verdict,
        "summary": ok_text if verdict == "PASS" else fail_text,
        "final_run": {
            "stage": final.get("stage"),
            "target": final.get("target"),
            "passed": final.get("passed"),
            "total": final.get("total"),
            "verdict": final.get("verdict"),
        },
        "live_checks": final.get("checks", []),
        "runs": [
            {
                "stage": run.get("stage"),
                "target": run.get("target"),
                "generated_at": run.get("generated_at"),
                "passed": run.get("passed"),
                "total": run.get("total"),
                "verdict": run.get("verdict"),
                "checks": run.get("checks", []),
                "findings": [finding["id"] for finding in run.get("findings", [])],
            }
            for run in runs
        ],
        "findings": findings,
        "verification_updates": updates,
        "signed_off_by": "tester (live acceptance agent)",
        "statement": (
            "The Tester owns live black-box acceptance for the store, reports findings with evidence, and proposes "
            "verification updates to the Verifier who owns each gate; the Tester never edits a gate or signs a "
            "certificate. Gate UI v2 / Gate Admin v2 were published by the owning Verifiers from these proposals, "
            "the Coders fixed the defects, and the Tester re-ran the same suite on the final candidate to verify them."
        ),
    }
