"""HTTP server for the store: JSON API, static storefront and owner dashboard.

Same-origin layout:
  /                     storefront (shop_server-site)
  /admin/               owner dashboard (shop_server-dashboard)
  /api/...              JSON API

Stage flags reproduce the first-pass defects the agents must catch:
  stage 1: admin read endpoints leak without a session, checkout is the naive path
  stage 2: reads are guarded, checkout is still the naive path
  stage 3: atomic checkout, idempotent retries, every admin route guarded
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import signal
import sys
import threading
import traceback
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from shop_pages.catalog import STORE_NAME

from .config import (
    DASHBOARD_DIR,
    DATA_DIR,
    DB_NAME,
    DEFAULT_HOST,
    DEFAULT_PORT,
    SITE_DIR,
    STAGES,
    now_iso,
)
from .db import MAX_IMAGE_BYTES, Store
from .errors import AppError
from .security import (
    HSTS,
    LOGIN_GLOBAL_LIMIT,
    LOGIN_LIMIT,
    LOGIN_WINDOW,
    ORDER_WINDOW,
    SECURITY_HEADERS,
    RateLimiter,
    client_address,
    env_flag,
)

MAX_BODY = 1_048_576
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
}

RE_LOGIN = re.compile(r"^/api/admin/login$")
RE_IMAGES = re.compile(r"^/api/admin/images$")
RE_MEDIA = re.compile(r"^/media/([0-9a-f]{32}\.(?:jpg|png|webp))$")
RE_LOGOUT = re.compile(r"^/api/admin/logout$")
RE_SESSION = re.compile(r"^/api/admin/session$")
RE_PRODUCTS = re.compile(r"^/api/admin/products$")
RE_PRODUCT = re.compile(r"^/api/admin/products/([^/]+)$")
RE_STOCK = re.compile(r"^/api/admin/products/([^/]+)/stock$")
RE_INVOICES = re.compile(r"^/api/admin/invoices$")
RE_INVOICE = re.compile(r"^/api/admin/invoices/([^/]+)$")
RE_VOID = re.compile(r"^/api/admin/invoices/([^/]+)/void$")
RE_OVERVIEW = re.compile(r"^/api/admin/overview$")


COMPRESSIBLE = {".html", ".css", ".js", ".json", ".svg", ".txt", ".webmanifest"}
_FILE_CACHE: dict[Path, tuple[tuple[int, int], bytes, bytes | None, str]] = {}


def load_static(target: Path) -> tuple[bytes, bytes | None, str]:
    """Return (body, gzip body, etag), re-reading only when the file changes."""
    info = target.stat()
    version = (info.st_mtime_ns, info.st_size)
    cached = _FILE_CACHE.get(target)
    if cached is None or cached[0] != version:
        body = target.read_bytes()
        packed = gzip.compress(body, 9) if target.suffix.lower() in COMPRESSIBLE else None
        cached = (version, body, packed, hashlib.sha256(body).hexdigest()[:20])
        _FILE_CACHE[target] = cached
    return cached[1], cached[2], cached[3]


@dataclass
class App:
    store: Store
    site_dir: Path
    dashboard_dir: Path
    stage: int = 3
    race_delay: float = 0.15
    production: bool = False
    trust_proxy: bool = False
    order_limit: int = 0

    def __post_init__(self) -> None:
        self.login_limiter = RateLimiter(LOGIN_LIMIT, LOGIN_WINDOW)
        self.login_ceiling = RateLimiter(LOGIN_GLOBAL_LIMIT, LOGIN_WINDOW)
        self.order_limiter = RateLimiter(self.order_limit, ORDER_WINDOW)

    @property
    def order_mode(self) -> str:
        return "safe" if self.stage >= 3 else "naive"

    @property
    def admin_reads_open(self) -> bool:
        return self.stage < 2


class VastraHandler(BaseHTTPRequestHandler):
    server_version = "VastraStore/3.0"
    protocol_version = "HTTP/1.1"
    app: App
    timeout = 30  # drop connections that stall

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def log_request(self, code: object = "-", size: object = "-") -> None:
        if self.app.production:  # path only: query strings are never logged
            print(f"{now_iso()} {self.command} {urlsplit(self.path).path!r} {int(code)}", file=sys.stderr, flush=True)

    def _client(self) -> str:
        return client_address(self.headers, self.client_address[0], self.app.trust_proxy)

    def _throttle(self, limiter: RateLimiter, key: str) -> None:
        wait = limiter.hit(key)
        if wait:
            self.close_connection = True
            self._retry_after = wait
            raise AppError(429, "rate_limited", f"Too many attempts. Try again in {wait} seconds.")

    # -- low level responses ------------------------------------------------

    def _send_bytes(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if not extra or "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        if self.app.production:
            self.send_header("Strict-Transport-Security", HSTS)
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: dict, extra: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", extra)

    def _send_error(self, error: AppError) -> None:
        extra = {"WWW-Authenticate": "Bearer"} if error.status == 401 else None
        if error.status == 429:
            extra = {"Retry-After": str(self._retry_after)}
        if self.command not in ("GET", "HEAD"):
            self.close_connection = True  # the request body may be unread
        self._send_json(error.status, error.as_dict(), extra)

    # -- request helpers ----------------------------------------------------

    def _read_json(self) -> object:
        length_raw = self.headers.get("Content-Length")
        if length_raw is None:
            length = 0
        else:
            try:
                length = int(length_raw)
            except ValueError:
                raise AppError(400, "invalid_request", "Content-Length must be an integer.")
        if length > MAX_BODY:
            raise AppError(413, "payload_too_large", "Request body is larger than 1 MB.")
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise AppError(400, "invalid_json", "Request body must be UTF-8 JSON.")
        if not text.strip():
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise AppError(400, "invalid_json", "Request body is not valid JSON.")

    def _read_photo(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise AppError(400, "invalid_request", "Content-Length must be an integer.")
        if length > MAX_IMAGE_BYTES:
            raise AppError(413, "payload_too_large", "The photo is larger than 3 MB.")
        data = self.rfile.read(length) if length > 0 else b""
        if not data or len(data) != length:
            raise AppError(400, "invalid_request", "No photo was received.")
        return data

    def _bearer_token(self) -> str | None:
        header = self.headers.get("Authorization", "")
        if not header:
            return None
        parts = header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return None
        return parts[1].strip() or None

    def _require_session(self) -> tuple[str, dict]:
        token = self._bearer_token()
        info = self.app.store.session_info(token) if token else None
        if info is None:
            raise AppError(401, "unauthorized", "Owner sign-in is required for this resource.")
        return token, info  # type: ignore[return-value]

    def _grab_session(self, *, allow_open: bool = False) -> tuple[str | None, dict | None]:
        if allow_open and self.app.admin_reads_open:
            return None, None
        token, info = self._require_session()
        return token, info

    def _invoice_id(self, raw: str) -> int:
        if not raw.isdigit():
            raise AppError(404, "invoice_not_found", "No invoice with that id.")
        return int(raw)

    # -- static files -------------------------------------------------------

    def _serve_file(self, root: Path, relative: str) -> None:
        root = root.resolve()
        try:
            target = (root / relative).resolve()
            target.relative_to(root)
        except (ValueError, OSError):
            raise AppError(404, "not_found", "Resource not found.")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            raise AppError(404, "not_found", "Resource not found.")
        content_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        body, packed, digest = load_static(target)
        # "no-cache" lets the browser keep a copy but check it is current each time.
        cache = {"Cache-Control": "no-cache", "Accept-Ranges": "bytes"}
        use_gzip = (packed is not None and "gzip" in self.headers.get("Accept-Encoding", "")
                    and not self.headers.get("Range"))
        etag = f'"{digest}{"-gz" if use_gzip else ""}"'
        cache["ETag"] = etag
        if packed is not None:
            cache["Vary"] = "Accept-Encoding"
        if etag in self.headers.get("If-None-Match", ""):
            self._send_bytes(304, b"", content_type, cache)
            return
        # Single byte ranges: Safari and iOS will not play video or audio without them.
        match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", self.headers.get("Range", ""))
        if not match or not any(match.groups()):
            if use_gzip:
                cache["Content-Encoding"] = "gzip"
            self._send_bytes(200, packed if use_gzip else body, content_type, cache)
            return
        first, last = match.groups()
        size = len(body)
        start = int(first) if first else max(size - int(last), 0)
        end = min(int(last), size - 1) if first and last else size - 1
        if start > end:
            self._send_bytes(416, b"", content_type, {"Content-Range": f"bytes */{size}"})
            return
        self._send_bytes(206, body[start:end + 1], content_type,
                         {**cache, "Content-Range": f"bytes {start}-{end}/{size}"})

    def _products_js(self) -> None:
        """The shop's catalogue, from the database, so dashboard edits show up at once."""
        def clean(text: object) -> str:
            return re.sub(r'[<>"]', "", str(text))

        catalogue = []
        for item in self.app.store.list_products(public_only=True):
            colors = [{"name": clean(c["name"]), "hex": c["hex"], "image": clean(c.get("image", ""))} for c in item["colors"]
                      if re.fullmatch(r"#[0-9a-fA-F]{3,8}", str(c.get("hex", "")))]
            compare = item["compare_at_paise"]
            catalogue.append({
                "id": item["id"], "name": clean(item["name"]), "category": clean(item["category"]),
                "price": item["price_paise"] / 100, "compareAt": compare / 100 if compare else None,
                "badge": clean(item["badge"]), "image": clean(item["image"]),
                "sizes": [clean(size) for size in item["sizes"]] or ["One Size"],
                "colors": colors or [{"name": "Standard", "hex": "#cccccc"}],
                "description": clean(item["description"]),
            })
        body = "window.VASTRA_PRODUCTS = " + json.dumps(catalogue, ensure_ascii=False) + ";\n"
        self._send_bytes(200, body.encode("utf-8"), CONTENT_TYPES[".js"])

    def _static(self, path: str) -> None:
        media = RE_MEDIA.match(path)
        if media:
            data, mime = self.app.store.get_image(media.group(1))
            # The name is a hash of the photo, so a changed photo always gets a new address.
            self._send_bytes(200, data, mime, {"Cache-Control": "public, max-age=31536000, immutable"})
            return
        if path == "/products.js":
            self._products_js()
            return
        if path == "/" or path == "/index.html":
            self._serve_file(self.app.site_dir, "index.html")
            return
        if path == "/admin" or path == "/admin/":
            if path == "/admin":
                self._send_bytes(301, b"", "text/plain; charset=utf-8", {"Location": "/admin/"})
            else:
                self._serve_file(self.app.dashboard_dir, "index.html")
            return
        if path.startswith("/admin/"):
            self._serve_file(self.app.dashboard_dir, unquote(path[len("/admin/"):]))
            return
        if path.startswith("/api/"):
            raise AppError(404, "not_found", "No such API endpoint.")
        self._serve_file(self.app.site_dir, unquote(path.lstrip("/")))

    # -- dispatch -----------------------------------------------------------

    def _dispatch(self, method: str) -> None:
        app = self.app
        parsed = urlsplit(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        store = app.store

        if method in ("GET", "HEAD"):
            if path == "/api/health":
                self._send_json(200, {"health": {"status": "ok", "service": "vastra-store", "stage": app.stage, "time": now_iso()}})
                return
            if path == "/api/products":
                self._send_json(200, {"products": store.list_products(public_only=True)})
                return
            if RE_SESSION.match(path):
                _, info = self._require_session()
                self._send_json(200, {"session": info})
                return
            if RE_PRODUCTS.match(path):
                self._grab_session(allow_open=True)
                self._send_json(200, {"products": store.list_products(public_only=False)})
                return
            if RE_PRODUCT.match(path):
                raise AppError(405, "method_not_allowed", "Use PATCH to edit a product.")
            if RE_STOCK.match(path):
                raise AppError(405, "method_not_allowed", "Use POST to adjust stock.")
            if RE_INVOICES.match(path):
                self._grab_session(allow_open=True)
                status = query.get("status", [None])[0]
                limit_raw = query.get("limit", [None])[0]
                limit = 50
                if limit_raw is not None:
                    try:
                        limit = int(limit_raw)
                    except ValueError:
                        raise AppError(400, "invalid_request", "'limit' must be an integer.")
                self._send_json(200, {"invoices": store.list_invoices(status=status, limit=limit)})
                return
            if RE_INVOICE.match(path):
                self._grab_session(allow_open=True)
                invoice = store.get_invoice(self._invoice_id(RE_INVOICE.match(path).group(1)))
                self._send_json(200, {"invoice": invoice})
                return
            if RE_VOID.match(path):
                raise AppError(405, "method_not_allowed", "Use POST to void an invoice.")
            if RE_OVERVIEW.match(path):
                self._grab_session(allow_open=True)
                self._send_json(200, {"overview": store.overview()})
                return
            if path.startswith("/api/") or path in ("/api",):
                raise AppError(404, "not_found", "No such API endpoint.")
            if path == "/admin":
                self._send_bytes(301, b"", "text/plain; charset=utf-8", {"Location": "/admin/"})
                return
            self._static(path)
            return

        if method == "POST":
            if path == "/api/orders":
                self._throttle(app.order_limiter, self._client())
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise AppError(400, "invalid_request", "Request body must be a JSON object.")
                result = store.create_order(payload, mode=app.order_mode, race_delay=app.race_delay)
                self._send_json(200 if result["replayed"] else 201, result)
                return
            if RE_LOGIN.match(path):
                client = self._client()
                self._throttle(app.login_limiter, client)
                self._throttle(app.login_ceiling, "all")
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise AppError(400, "invalid_request", "Request body must be a JSON object.")
                session = store.login(payload.get("passcode"))
                app.login_limiter.reset(client)
                self._send_json(200, {"session": session})
                return
            if RE_LOGOUT.match(path):
                token, _ = self._require_session()
                store.logout(token)
                self._send_json(200, {"ok": True})
                return
            if RE_IMAGES.match(path):
                self._require_session()
                self._send_json(201, {"image": store.add_image(self._read_photo())})
                return
            if RE_PRODUCTS.match(path):
                self._require_session()
                payload = self._read_json()
                self._send_json(201, {"product": store.create_product(payload)})
                return
            if RE_STOCK.match(path):
                self._require_session()
                payload = self._read_json()
                if not isinstance(payload, dict):
                    raise AppError(400, "invalid_request", "Request body must be a JSON object.")
                product_id = unquote(RE_STOCK.match(path).group(1))
                result = store.adjust_stock(product_id, set_to=payload.get("set"), delta=payload.get("delta"), note=payload.get("note", ""))
                self._send_json(200, result)
                return
            if RE_INVOICES.match(path):
                self._require_session()
                payload = self._read_json()
                self._send_json(201, {"invoice": store.create_manual_invoice(payload)})
                return
            if RE_VOID.match(path):
                self._require_session()
                invoice = store.void_invoice(self._invoice_id(RE_VOID.match(path).group(1)))
                self._send_json(200, {"invoice": invoice})
                return
            if path.startswith("/api/"):
                if any(regex.match(path) for regex in (RE_PRODUCT, RE_OVERVIEW, RE_SESSION, RE_INVOICE)):
                    raise AppError(405, "method_not_allowed", f"{method} is not supported on this resource.")
                raise AppError(404, "not_found", "No such API endpoint.")
            raise AppError(405, "method_not_allowed", "Static files are read-only.")

        if method == "PATCH":
            match = RE_PRODUCT.match(path)
            if match and not RE_STOCK.match(path):
                self._require_session()
                payload = self._read_json()
                product = store.update_product(unquote(match.group(1)), payload)
                self._send_json(200, {"product": product})
                return
            if path.startswith("/api/"):
                if any(regex.match(path) for regex in (RE_PRODUCTS, RE_INVOICES, RE_INVOICE, RE_VOID, RE_OVERVIEW, RE_SESSION)):
                    raise AppError(405, "method_not_allowed", f"{method} is not supported on this resource.")
                raise AppError(404, "not_found", "No such API endpoint.")
            raise AppError(405, "method_not_allowed", "Static files are read-only.")

        raise AppError(405, "method_not_allowed", f"{method} is not supported.")

    def _handle(self, method: str) -> None:
        try:
            self._dispatch(method)
        except AppError as error:
            self._send_error(error)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            traceback.print_exc(file=sys.stderr)
            try:
                self._send_error(AppError(500, "internal_error", "Unexpected server error."))
            except OSError:
                pass

    def do_GET(self) -> None:
        self._handle("GET")

    def do_HEAD(self) -> None:
        self._handle("HEAD")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_PATCH(self) -> None:
        self._handle("PATCH")

    def do_PUT(self) -> None:
        self._handle("PUT")

    def do_DELETE(self) -> None:
        self._handle("DELETE")


def make_handler(app: App) -> type[VastraHandler]:
    return type("BoundVastraHandler", (VastraHandler,), {"app": app})


class VastraServer:
    def __init__(self, *, data_dir: Path | str = DATA_DIR, db_path: Path | str | None = None,
                 site_dir: Path | str = SITE_DIR, dashboard_dir: Path | str = DASHBOARD_DIR,
                 host: str = "127.0.0.1", port: int = DEFAULT_PORT, stage: int = 3,
                 passcode: str | None = None, race_delay: float = 0.15,
                 production: bool = False, trust_proxy: bool = False, order_limit: int = 0) -> None:
        if stage not in STAGES:
            raise ValueError(f"stage must be one of {STAGES}")
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path) if db_path else self.data_dir / DB_NAME
        self.site_dir = Path(site_dir)
        self.dashboard_dir = Path(dashboard_dir)
        self.host = host
        self.port = int(port)
        self.stage = stage
        if production and stage != 3:
            raise ValueError("production mode requires stage 3")
        self.store = Store(self.db_path, passcode=passcode, production=production)
        self.app = App(self.store, self.site_dir, self.dashboard_dir, stage=stage,
                       race_delay=0.0 if production else race_delay, production=production,
                       trust_proxy=trust_proxy, order_limit=order_limit)
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "VastraServer":
        if self.httpd is not None:
            return self
        self.httpd = ThreadingHTTPServer((self.host, self.port), make_handler(self.app))
        self.httpd.daemon_threads = True
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        if self.httpd is None:
            return
        self.httpd.shutdown()
        self.httpd.server_close()
        if self.thread is not None:
            self.thread.join(timeout=3)
        self.httpd = None
        self.thread = None

    def serve_forever(self) -> None:
        self.start()
        assert self.thread is not None
        self.thread.join()

    def __enter__(self) -> "VastraServer":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Store + owner dashboard server")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT") or DEFAULT_PORT))
    parser.add_argument("--data-dir", default=os.environ.get("VASTRA_DATA_DIR") or str(DATA_DIR))
    parser.add_argument("--production", action="store_true", default=env_flag("VASTRA_PRODUCTION"),
                        help="require a strong VASTRA_OWNER_PASSCODE, limit orders, log requests, send HSTS")
    parser.add_argument("--db", default=None)
    parser.add_argument("--site", default=str(SITE_DIR))
    parser.add_argument("--dashboard", default=str(DASHBOARD_DIR))
    parser.add_argument("--stage", type=int, choices=STAGES, default=3)
    parser.add_argument("--passcode", default=None)
    parser.add_argument("--race-delay", type=float, default=0.15)
    parser.add_argument("--build", action="store_true", help="(re)build storefront and dashboard before serving")
    args = parser.parse_args(argv)

    if args.build:
        from .dashboard import build_dashboard
        from .storefront import build_storefront

        build_storefront(args.stage, Path(args.site))
        build_dashboard(args.stage, Path(args.dashboard))

    order_limit = int(os.environ.get("VASTRA_ORDER_LIMIT") or (20 if args.production else 0))
    server = VastraServer(
        production=args.production, trust_proxy=env_flag("VASTRA_TRUST_PROXY"), order_limit=order_limit,
        data_dir=Path(args.data_dir), db_path=args.db, site_dir=Path(args.site),
        dashboard_dir=Path(args.dashboard), host=args.host, port=args.port,
        stage=args.stage, passcode=args.passcode, race_delay=args.race_delay,
    )
    server.start()
    print(f"{STORE_NAME} server listening on http://{args.host}:{server.port}")
    print(f"  storefront : http://127.0.0.1:{server.port}/")
    print(f"  dashboard  : http://127.0.0.1:{server.port}/admin/")
    if not args.production:
        print(f"  passcode   : {server.store.owner_passcode()}  ({server.store.passcode_path})")
    sys.stdout.flush()

    def _stop(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    try:
        assert server.thread is not None
        server.thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
