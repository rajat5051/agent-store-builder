"""SQLite store for the store: catalogue stock, invoices, ledger, owner sessions.

All money is stored and returned as integer paise. Writes use BEGIN IMMEDIATE so
the safe checkout path is atomic and serialised; the staged "naive" path exists
only to reproduce the concurrency and idempotency defects the Tester must find.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shop_pages.catalog import NO_PHOTO, PRODUCTS, SEED_STOCK

from .config import LOW_STOCK_DEFAULT, PBKDF2_ITERATIONS, SESSION_HOURS, now_iso, today_utc
from .errors import AppError
from .security import MIN_PRODUCTION_PASSCODE

DEFAULT_IMAGE = f"assets/{NO_PHOTO}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price_paise INTEGER NOT NULL,
    compare_at_paise INTEGER,
    stock INTEGER NOT NULL DEFAULT 0,
    low_stock INTEGER NOT NULL DEFAULT 5,
    active INTEGER NOT NULL DEFAULT 1,
    badge TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    sizes TEXT NOT NULL DEFAULT '[]',
    colors TEXT NOT NULL DEFAULT '[]',
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    subtotal_paise INTEGER NOT NULL,
    discount_paise INTEGER NOT NULL DEFAULT 0,
    total_paise INTEGER NOT NULL,
    customer_name TEXT NOT NULL DEFAULT '',
    customer_email TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    voided_at TEXT
);
CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    product_id TEXT NOT NULL,
    name TEXT NOT NULL,
    size TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL DEFAULT '',
    qty INTEGER NOT NULL,
    unit_price_paise INTEGER NOT NULL,
    line_total_paise INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_invoice_items_invoice ON invoice_items(invoice_id);
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id TEXT NOT NULL,
    delta INTEGER NOT NULL,
    reason TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    invoice_id INTEGER,
    balance_after INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT 'owner'
);
CREATE TABLE IF NOT EXISTS images (
    name TEXT PRIMARY KEY,
    mime TEXT NOT NULL,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
IMAGE_RE = re.compile(r"^(assets/[A-Za-z0-9._-]{1,80}|media/[0-9a-f]{32}\.(jpg|png|webp))$")
UNSAFE_RE = re.compile(r'[<>"]')
MAX_IMAGE_BYTES = 3_000_000
MAX_IMAGES = 300


def _image_type(data: bytes) -> tuple[str, str] | None:
    """Trust the file's own first bytes, never its name. SVG is refused because it can carry scripts."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def _image(value: object, default: str = "") -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not IMAGE_RE.match(value):
        raise AppError(400, "invalid_request", "'image' must be an uploaded photo or a file in assets/.")
    return value


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _text(data: dict, field: str, *, required: bool = False, max_len: int = 200, default: str = "") -> str:
    value = data.get(field, None)
    if value is None:
        if required:
            raise AppError(400, "invalid_request", f"'{field}' is required.")
        return default
    if not isinstance(value, str):
        raise AppError(400, "invalid_request", f"'{field}' must be a string.")
    value = value.strip()
    if required and not value:
        raise AppError(400, "invalid_request", f"'{field}' cannot be empty.")
    if len(value) > max_len:
        raise AppError(400, "invalid_request", f"'{field}' is longer than {max_len} characters.")
    return value


def _int(data: dict, field: str, *, required: bool = False, minimum: int | None = None, maximum: int | None = None, default: int | None = None) -> int | None:
    value = data.get(field, None)
    if value is None:
        if required:
            raise AppError(400, "invalid_request", f"'{field}' is required.")
        return default
    if not _is_int(value):
        raise AppError(400, "invalid_request", f"'{field}' must be an integer.")
    if minimum is not None and value < minimum:
        raise AppError(400, "invalid_request", f"'{field}' must be at least {minimum}.")
    if maximum is not None and value > maximum:
        raise AppError(400, "invalid_request", f"'{field}' must be at most {maximum}.")
    return int(value)


def _sizes(value: object) -> list[str]:
    if value is None:
        return ["One Size"]
    if not isinstance(value, list) or not value or len(value) > 12:
        raise AppError(400, "invalid_request", "'sizes' must be a non-empty list of up to 12 sizes.")
    out: list[str] = []
    for entry in value:
        if not isinstance(entry, str) or not entry.strip() or len(entry.strip()) > 16:
            raise AppError(400, "invalid_request", "Each size must be a short non-empty string.")
        label = entry.strip()
        if UNSAFE_RE.search(label):
            raise AppError(400, "invalid_request", "Sizes cannot contain < > or double quotes.")
        if label not in out:
            out.append(label)
    return out


def _colors(value: object) -> list[dict]:
    if value is None:
        return [{"name": "Natural", "hex": "#cdb998"}]
    if not isinstance(value, list) or not value or len(value) > 8:
        raise AppError(400, "invalid_request", "'colors' must be a non-empty list of up to 8 colours.")
    out: list[dict] = []
    for entry in value:
        if not isinstance(entry, dict):
            raise AppError(400, "invalid_request", "Each colour must be an object with name and hex.")
        name = entry.get("name")
        hex_value = entry.get("hex")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 32:
            raise AppError(400, "invalid_request", "Each colour needs a name (up to 32 characters).")
        if not isinstance(hex_value, str) or not HEX_RE.match(hex_value.strip()):
            raise AppError(400, "invalid_request", "Each colour needs a hex value like #cdb998.")
        name = name.strip()
        if UNSAFE_RE.search(name):
            raise AppError(400, "invalid_request", "Colour names cannot contain < > or double quotes.")
        if name.lower() in (color["name"].lower() for color in out):
            raise AppError(400, "invalid_request", f"The colour '{name}' is listed twice.")
        color = {"name": name, "hex": hex_value.strip()}
        image = _image(entry.get("image"))
        if image:
            color["image"] = image
        out.append(color)
    return out


class Store:
    def __init__(self, path: Path | str, passcode: str | None = None, production: bool = False) -> None:
        self.production = production
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.passcode_path = self.path.parent / "owner-passcode.txt"
        self._init_db()
        self.ensure_owner(passcode)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    @contextmanager
    def _read(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _write(self):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            count = conn.execute("SELECT COUNT(*) AS n FROM products").fetchone()["n"]
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(invoice_items)")}
            if "color" not in columns:
                conn.execute("ALTER TABLE invoice_items ADD COLUMN color TEXT NOT NULL DEFAULT ''")
            self._refresh_drawings(conn)
            if count == 0:
                conn.execute("BEGIN IMMEDIATE")
                now = now_iso()
                for order, product in enumerate(PRODUCTS):
                    stock, low = SEED_STOCK.get(product["id"], (12, LOW_STOCK_DEFAULT))
                    compare = product.get("compareAt")
                    conn.execute(
                        "INSERT INTO products (id, name, category, price_paise, compare_at_paise, stock, low_stock,"
                        " active, badge, image, sizes, colors, description, sort_order, created_at, updated_at)"
                        " VALUES (?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?)",
                        (
                            product["id"],
                            product["name"],
                            product["category"],
                            int(product["price"]) * 100,
                            int(compare) * 100 if compare else None,
                            stock,
                            low,
                            product.get("badge", ""),
                            product.get("image", ""),
                            json.dumps(product.get("sizes", [])),
                            json.dumps(product.get("colors", [])),
                            product.get("description", ""),
                            order,
                            now,
                            now,
                        ),
                    )
                    if stock > 0:
                        conn.execute(
                            "INSERT INTO stock_movements (product_id, delta, reason, note, balance_after, created_at)"
                            " VALUES (?,?,?,?,?,?)",
                            (product["id"], stock, "opening", "Opening stock", stock, now),
                        )
                conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _refresh_drawings(conn: sqlite3.Connection) -> None:
        """Older databases may point at renamed drawings. Uploaded photos are never touched."""
        for item in PRODUCTS:
            row = conn.execute("SELECT image, colors FROM products WHERE id = ?", (item["id"],)).fetchone()
            if row is None or row["image"].startswith("media/"):
                continue
            drawings = {color["name"]: color.get("image") for color in item["colors"]}
            colors = json.loads(row["colors"])
            for color in colors:
                if drawings.get(color["name"]) and not str(color.get("image", "")).startswith("media/"):
                    color["image"] = drawings[color["name"]]
            conn.execute("UPDATE products SET image = ?, colors = ? WHERE id = ?", (item["image"], json.dumps(colors), item["id"]))

    # -- photos -------------------------------------------------------------

    def add_image(self, data: bytes) -> str:
        kind = _image_type(data)
        if kind is None:
            raise AppError(415, "unsupported_image", "Upload a JPG, PNG or WebP photo.")
        if len(data) > MAX_IMAGE_BYTES:
            raise AppError(413, "payload_too_large", "The photo is larger than 3 MB.")
        name = f"{hashlib.sha256(data).hexdigest()[:32]}.{kind[0]}"
        with self._write() as conn:
            self._drop_unused_images(conn)
            count = conn.execute("SELECT COUNT(*) AS n FROM images").fetchone()["n"]
            known = conn.execute("SELECT 1 FROM images WHERE name = ?", (name,)).fetchone()
            if count >= MAX_IMAGES and not known:
                raise AppError(409, "too_many_images", f"The store already has {MAX_IMAGES} photos. Replace some first.")
            conn.execute("INSERT OR REPLACE INTO images (name, mime, data, created_at) VALUES (?,?,?,?)",
                         (name, kind[1], data, now_iso()))
        return f"media/{name}"

    @staticmethod
    def _drop_unused_images(conn: sqlite3.Connection) -> None:
        used = " ".join(f"{row['image']} {row['colors']}" for row in conn.execute("SELECT image, colors FROM products"))
        day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        for row in conn.execute("SELECT name FROM images WHERE created_at < ?", (day_ago,)).fetchall():
            if row["name"] not in used:
                conn.execute("DELETE FROM images WHERE name = ?", (row["name"],))

    def get_image(self, name: str) -> tuple[bytes, str]:
        with self._read() as conn:
            row = conn.execute("SELECT data, mime FROM images WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise AppError(404, "not_found", "Resource not found.")
        return bytes(row["data"]), row["mime"]

    # -- owner auth ---------------------------------------------------------

    def ensure_owner(self, passcode: str | None = None) -> None:
        with self._write() as conn:
            existing = conn.execute("SELECT value FROM settings WHERE key = 'passcode_hash'").fetchone()
            if existing and not self.production:
                return
            candidate = passcode or os.environ.get("VASTRA_OWNER_PASSCODE")
            if not candidate and self.passcode_path.is_file():
                candidate = self.passcode_path.read_text().strip()
            if self.production:
                # The environment is the source of truth, so changing it rotates the passcode.
                candidate = str(passcode or os.environ.get("VASTRA_OWNER_PASSCODE") or "").strip()
                if len(candidate) < MIN_PRODUCTION_PASSCODE:
                    raise ValueError(f"production needs VASTRA_OWNER_PASSCODE with {MIN_PRODUCTION_PASSCODE}+ characters")
                self.passcode_path.unlink(missing_ok=True)
                if existing:
                    if self._matches(candidate, existing["value"]):
                        return
                    conn.execute("DELETE FROM settings WHERE key = 'passcode_hash'")
                    conn.execute("DELETE FROM sessions")
            if not candidate:
                candidate = f"{secrets.randbelow(10**6):06d}"
            candidate = str(candidate).strip()
            if len(candidate) < 4:
                raise ValueError("owner passcode must be at least 4 characters")
            salt = os.urandom(16)
            digest = hashlib.pbkdf2_hmac("sha256", candidate.encode(), salt, PBKDF2_ITERATIONS)
            encoded = f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"
            conn.execute("INSERT INTO settings (key, value) VALUES ('passcode_hash', ?)", (encoded,))
            if not self.production:
                self.passcode_path.write_text(candidate + "\n")
                os.chmod(self.passcode_path, 0o600)

    def owner_passcode(self) -> str:
        return self.passcode_path.read_text().strip() if self.passcode_path.is_file() else ""

    def verify_passcode(self, passcode: object) -> bool:
        if not isinstance(passcode, str) or not passcode:
            return False
        with self._read() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'passcode_hash'").fetchone()
        if row is None:
            return False
        return self._matches(passcode, row["value"])

    @staticmethod
    def _matches(passcode: str, encoded: str) -> bool:
        try:
            scheme, iterations, salt_hex, digest_hex = encoded.split("$")
            if scheme != "pbkdf2_sha256":
                return False
            salt = bytes.fromhex(salt_hex)
            actual = hashlib.pbkdf2_hmac("sha256", passcode.encode(), salt, int(iterations))
            return hmac.compare_digest(actual.hex(), digest_hex)
        except (ValueError, TypeError):
            return False

    def login(self, passcode: object) -> dict:
        if not self.verify_passcode(passcode):
            raise AppError(401, "invalid_passcode", "That owner passcode is not correct.")
        token = secrets.token_urlsafe(24)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        created = now_iso()
        expires = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds")
        with self._write() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (created,))
            conn.execute(
                "INSERT INTO sessions (token_hash, created_at, expires_at, label) VALUES (?,?,?,?)",
                (token_hash, created, expires, "owner"),
            )
        return {"token": token, "expires_at": expires, "label": "owner"}

    def session_info(self, token: object) -> dict | None:
        if not isinstance(token, str) or not token:
            return None
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self._read() as conn:
            row = conn.execute(
                "SELECT created_at, expires_at, label FROM sessions WHERE token_hash = ? AND expires_at > ?",
                (token_hash, now_iso()),
            ).fetchone()
        if row is None:
            return None
        return {"created_at": row["created_at"], "expires_at": row["expires_at"], "label": row["label"]}

    def logout(self, token: object) -> bool:
        if not isinstance(token, str) or not token:
            return False
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        with self._write() as conn:
            cur = conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        return cur.rowcount > 0

    # -- products -----------------------------------------------------------

    @staticmethod
    def _product_dict(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "category": row["category"],
            "price_paise": int(row["price_paise"]),
            "compare_at_paise": int(row["compare_at_paise"]) if row["compare_at_paise"] is not None else None,
            "stock": int(row["stock"]),
            "low_stock": int(row["low_stock"]),
            "active": bool(row["active"]),
            "badge": row["badge"],
            "image": row["image"],
            "sizes": json.loads(row["sizes"]),
            "colors": json.loads(row["colors"]),
            "description": row["description"],
            "sort_order": int(row["sort_order"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_products(self, public_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM products"
        if public_only:
            sql += " WHERE active = 1"
        sql += " ORDER BY sort_order ASC, name ASC"
        with self._read() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._product_dict(row) for row in rows]

    def get_product(self, product_id: str) -> dict:
        with self._read() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if row is None:
            raise AppError(404, "product_not_found", f"No product with id '{product_id}'.")
        return self._product_dict(row)

    def create_product(self, data: object) -> dict:
        if not isinstance(data, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        product_id = _text(data, "id", required=True, max_len=40)
        if not SLUG_RE.match(product_id):
            raise AppError(400, "invalid_request", "'id' must be a lowercase slug like 'linen-scarf'.")
        name = _text(data, "name", required=True, max_len=80)
        category = _text(data, "category", required=True, max_len=40)
        price = _int(data, "price_paise", required=True, minimum=100, maximum=100_000_000)
        compares_raw = data.get("compare_at_paise")
        compare_at = None
        if compares_raw is not None:
            compare_at = _int(data, "compare_at_paise", minimum=0, maximum=100_000_000)
            if compare_at is not None and compare_at < price:
                raise AppError(400, "invalid_request", "'compare_at_paise' cannot be below 'price_paise'.")
        stock = _int(data, "stock", minimum=0, maximum=1_000_000, default=0)
        low_stock = _int(data, "low_stock", minimum=0, maximum=10_000, default=LOW_STOCK_DEFAULT)
        badge = _text(data, "badge", max_len=24)
        image = _image(data.get("image"), DEFAULT_IMAGE)
        description = _text(data, "description", max_len=400)
        sizes = _sizes(data.get("sizes"))
        colors = _colors(data.get("colors"))
        active = data.get("active", True)
        if not isinstance(active, bool):
            raise AppError(400, "invalid_request", "'active' must be true or false.")
        now = now_iso()
        with self._write() as conn:
            if conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone():
                raise AppError(409, "product_exists", f"A product with id '{product_id}' already exists.")
            order_row = conn.execute("SELECT COALESCE(MAX(sort_order), -1) + 1 AS next FROM products").fetchone()
            conn.execute(
                "INSERT INTO products (id, name, category, price_paise, compare_at_paise, stock, low_stock, active,"
                " badge, image, sizes, colors, description, sort_order, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (product_id, name, category, price, compare_at, stock, low_stock, int(active), badge, image,
                 json.dumps(sizes), json.dumps(colors), description, int(order_row["next"]), now, now),
            )
            if stock > 0:
                conn.execute(
                    "INSERT INTO stock_movements (product_id, delta, reason, note, balance_after, created_at)"
                    " VALUES (?,?,?,?,?,?)",
                    (product_id, stock, "opening", "New product opening stock", stock, now),
                )
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return self._product_dict(row)

    def update_product(self, product_id: str, data: object) -> dict:
        if not isinstance(data, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        changes: dict[str, object] = {}
        if "name" in data:
            changes["name"] = _text(data, "name", required=True, max_len=80)
        if "category" in data:
            changes["category"] = _text(data, "category", required=True, max_len=40)
        if "price_paise" in data:
            changes["price_paise"] = _int(data, "price_paise", required=True, minimum=100, maximum=100_000_000)
        if "compare_at_paise" in data:
            raw = data.get("compare_at_paise")
            changes["compare_at_paise"] = None if raw is None else _int(data, "compare_at_paise", minimum=0, maximum=100_000_000)
        if "low_stock" in data:
            changes["low_stock"] = _int(data, "low_stock", required=True, minimum=0, maximum=10_000)
        if "badge" in data:
            changes["badge"] = _text(data, "badge", max_len=24)
        if "image" in data:
            changes["image"] = _image(data.get("image"), DEFAULT_IMAGE)
        if "description" in data:
            changes["description"] = _text(data, "description", max_len=400)
        if "sizes" in data:
            changes["sizes"] = json.dumps(_sizes(data.get("sizes")))
        if "colors" in data:
            changes["colors"] = json.dumps(_colors(data.get("colors")))
        if "active" in data:
            if not isinstance(data.get("active"), bool):
                raise AppError(400, "invalid_request", "'active' must be true or false.")
            changes["active"] = int(data["active"])
        if not changes:
            raise AppError(400, "invalid_request", "No editable product fields were provided.")
        with self._write() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if row is None:
                raise AppError(404, "product_not_found", f"No product with id '{product_id}'.")
            price = changes.get("price_paise", row["price_paise"])
            compare_at = changes.get("compare_at_paise", row["compare_at_paise"])
            if compare_at is not None and compare_at < price:
                raise AppError(400, "invalid_request", "'compare_at_paise' cannot be below 'price_paise'.")
            changes["updated_at"] = now_iso()
            assignments = ", ".join(f"{column} = ?" for column in changes)
            conn.execute(
                f"UPDATE products SET {assignments} WHERE id = ?",
                (*changes.values(), product_id),
            )
            updated = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return self._product_dict(updated)

    def adjust_stock(self, product_id: str, *, set_to: int | None = None, delta: int | None = None, note: str = "") -> dict:
        if (set_to is None) == (delta is None):
            raise AppError(400, "invalid_request", "Provide exactly one of 'set' or 'delta'.")
        if set_to is not None and not _is_int(set_to):
            raise AppError(400, "invalid_request", "'set' must be an integer.")
        if delta is not None and not _is_int(delta):
            raise AppError(400, "invalid_request", "'delta' must be an integer.")
        if set_to is not None and set_to < 0:
            raise AppError(400, "invalid_request", "'set' cannot be negative.")
        if delta is not None and abs(delta) > 1_000_000:
            raise AppError(400, "invalid_request", "'delta' is out of range.")
        if not isinstance(note, str) or len(note.strip()) > 120:
            raise AppError(400, "invalid_request", "'note' must be at most 120 characters.")
        note = note.strip()
        with self._write() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if row is None:
                raise AppError(404, "product_not_found", f"No product with id '{product_id}'.")
            current = int(row["stock"])
            new_value = int(set_to) if set_to is not None else current + int(delta or 0)
            if new_value < 0:
                raise AppError(
                    409,
                    "insufficient_stock",
                    f"{row['name']} has only {current} in stock; cannot reduce to {new_value}.",
                    {"product_id": product_id, "available": current},
                )
            change = new_value - current
            now = now_iso()
            conn.execute("UPDATE products SET stock = ?, updated_at = ? WHERE id = ?", (new_value, now, product_id))
            reason = "set" if set_to is not None else ("restock" if change >= 0 else "manual")
            cur = conn.execute(
                "INSERT INTO stock_movements (product_id, delta, reason, note, balance_after, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (product_id, change, reason, note or ("Stock count set" if set_to is not None else "Manual adjustment"), new_value, now),
            )
            updated = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            movement = conn.execute("SELECT * FROM stock_movements WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"product": self._product_dict(updated), "movement": self._movement_dict(movement)}

    @staticmethod
    def _movement_dict(row: sqlite3.Row) -> dict:
        data = {
            "id": int(row["id"]),
            "product_id": row["product_id"],
            "delta": int(row["delta"]),
            "reason": row["reason"],
            "note": row["note"],
            "invoice_id": row["invoice_id"],
            "balance_after": int(row["balance_after"]),
            "created_at": row["created_at"],
        }
        try:
            data["product_name"] = row["product_name"]
        except (IndexError, KeyError):
            pass
        return data

    # -- order pricing ------------------------------------------------------

    @staticmethod
    def _parse_order_items(payload: object) -> list[tuple[str, str, str, int]]:
        if not isinstance(payload, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        raw_items = payload.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise AppError(400, "invalid_request", "'items' must be a non-empty list.")
        if len(raw_items) > 20:
            raise AppError(400, "invalid_request", "An order can contain at most 20 lines.")
        merged: dict[tuple[str, str, str], int] = {}
        order: list[tuple[str, str, str]] = []
        for index, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                raise AppError(400, "invalid_request", f"items[{index}] must be an object.")
            product_id = raw.get("product_id")
            if not isinstance(product_id, str) or not product_id.strip() or len(product_id) > 40:
                raise AppError(400, "invalid_request", f"items[{index}].product_id is required.")
            qty = raw.get("qty")
            if not _is_int(qty) or qty < 1 or qty > 50:
                raise AppError(400, "invalid_request", f"items[{index}].qty must be an integer from 1 to 50.")
            size = raw.get("size", "")
            if size is None:
                size = ""
            if not isinstance(size, str) or len(size.strip()) > 16:
                raise AppError(400, "invalid_request", f"items[{index}].size must be a short string.")
            color = raw.get("color") or ""
            if not isinstance(color, str) or len(color.strip()) > 32:
                raise AppError(400, "invalid_request", f"items[{index}].color must be a short string.")
            key = (product_id.strip(), size.strip(), color.strip())
            if key in merged:
                merged[key] += qty
            else:
                merged[key] = qty
                order.append(key)
        if sum(merged.values()) > 100:
            raise AppError(400, "invalid_request", "An order can contain at most 100 units.")
        return [(*key, merged[key]) for key in order]

    def _price_lines(self, conn: sqlite3.Connection, payload: object) -> tuple[list[dict], int]:
        wanted = self._parse_order_items(payload)
        items: list[dict] = []
        subtotal = 0
        for product_id, size, color, qty in wanted:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if row is None:
                raise AppError(422, "unknown_product", f"Unknown product '{product_id}'.", {"product_id": product_id})
            if not row["active"]:
                raise AppError(422, "product_unavailable", f"'{row['name']}' is not available for sale.", {"product_id": product_id})
            sizes = json.loads(row["sizes"])
            if size and sizes and size not in sizes:
                raise AppError(422, "invalid_size", f"Size '{size}' is not offered for {row['name']}.", {"product_id": product_id, "sizes": sizes})
            offered = [entry["name"] for entry in json.loads(row["colors"])]
            if color and color not in offered:
                raise AppError(422, "invalid_color", f"Colour '{color}' is not offered for {row['name']}.", {"product_id": product_id, "colors": offered})
            unit = int(row["price_paise"])
            line_total = unit * qty
            subtotal += line_total
            items.append({
                "product_id": product_id,
                "name": row["name"],
                "size": size,
                "color": color,
                "qty": qty,
                "unit_price_paise": unit,
                "line_total_paise": line_total,
            })
        return items, subtotal

    @staticmethod
    def _customer_fields(payload: dict, default_name: str) -> dict:
        name = _text(payload, "customer_name", max_len=80, default=default_name)
        email = _text(payload, "customer_email", max_len=120)
        if email and not EMAIL_RE.match(email):
            raise AppError(400, "invalid_request", "'customer_email' is not a valid email address.")
        notes = _text(payload, "notes", max_len=300)
        return {"customer_name": name, "customer_email": email, "notes": notes}

    # -- invoices -----------------------------------------------------------

    def _next_invoice_number(self, conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT value FROM counters WHERE name = 'invoice'").fetchone()
        next_value = (int(row["value"]) if row else 0) + 1
        if row:
            conn.execute("UPDATE counters SET value = ? WHERE name = 'invoice'", (next_value,))
        else:
            conn.execute("INSERT INTO counters (name, value) VALUES ('invoice', ?)", (next_value,))
        return f"INV-{next_value:06d}"

    def _insert_invoice(self, conn: sqlite3.Connection, *, source: str, items: list[dict], subtotal: int, discount: int,
                        total: int, customer: dict, idempotency_key: str | None = None) -> int:
        number = self._next_invoice_number(conn)
        cur = conn.execute(
            "INSERT INTO invoices (number, source, status, subtotal_paise, discount_paise, total_paise,"
            " customer_name, customer_email, notes, idempotency_key, created_at)"
            " VALUES (?,?,'paid',?,?,?,?,?,?,?,?)",
            (number, source, subtotal, discount, total, customer["customer_name"], customer["customer_email"],
             customer["notes"], idempotency_key, now_iso()),
        )
        invoice_id = int(cur.lastrowid)
        for item in items:
            conn.execute(
                "INSERT INTO invoice_items (invoice_id, product_id, name, size, color, qty, unit_price_paise, line_total_paise)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (invoice_id, item["product_id"], item["name"], item["size"], item["color"], item["qty"], item["unit_price_paise"],
                 item["line_total_paise"]),
            )
        return invoice_id

    def _record_sale_movements(self, conn: sqlite3.Connection, invoice_id: int, items: list[dict], now: str) -> None:
        for item in items:
            row = conn.execute("SELECT stock FROM products WHERE id = ?", (item["product_id"],)).fetchone()
            balance = int(row["stock"])
            conn.execute(
                "INSERT INTO stock_movements (product_id, delta, reason, note, invoice_id, balance_after, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (item["product_id"], -item["qty"], "sale", "", invoice_id, balance, now),
            )

    def _commit_sale(self, conn: sqlite3.Connection, *, source: str, payload: dict, items: list[dict], subtotal: int,
                     discount: int, total: int, customer: dict, idempotency_key: str | None = None,
                     now: str | None = None) -> int:
        shortages = []
        wanted: dict[str, int] = {}  # sizes and colours share one stock count
        for item in items:
            wanted[item["product_id"]] = wanted.get(item["product_id"], 0) + item["qty"]
        for product_id, qty in wanted.items():
            row = conn.execute("SELECT name, stock FROM products WHERE id = ?", (product_id,)).fetchone()
            available = int(row["stock"])
            if available < qty:
                shortages.append({
                    "product_id": product_id,
                    "name": row["name"],
                    "requested": qty,
                    "available": available,
                })
        if shortages:
            first = shortages[0]
            raise AppError(
                409,
                "insufficient_stock",
                f"Only {first['available']} left of {first['name']}, but {first['requested']} were requested.",
                {"items": shortages},
            )
        now = now or now_iso()
        invoice_id = self._insert_invoice(
            conn, source=source, items=items, subtotal=subtotal, discount=discount, total=total,
            customer=customer, idempotency_key=idempotency_key,
        )
        for item in items:
            conn.execute(
                "UPDATE products SET stock = stock - ?, updated_at = ? WHERE id = ? AND stock >= ?",
                (item["qty"], now, item["product_id"], item["qty"]),
            )
        self._record_sale_movements(conn, invoice_id, items, now)
        return invoice_id

    def _load_invoice(self, conn: sqlite3.Connection, invoice_id: int) -> dict:
        row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if row is None:
            raise AppError(404, "invoice_not_found", f"No invoice with id {invoice_id}.")
        items = conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC", (invoice_id,)).fetchall()
        return {
            "id": int(row["id"]),
            "number": row["number"],
            "source": row["source"],
            "status": row["status"],
            "subtotal_paise": int(row["subtotal_paise"]),
            "discount_paise": int(row["discount_paise"]),
            "total_paise": int(row["total_paise"]),
            "customer_name": row["customer_name"],
            "customer_email": row["customer_email"],
            "notes": row["notes"],
            "idempotency_key": row["idempotency_key"],
            "created_at": row["created_at"],
            "voided_at": row["voided_at"],
            "item_count": sum(int(item["qty"]) for item in items),
            "items": [
                {
                    "product_id": item["product_id"],
                    "name": item["name"],
                    "size": item["size"],
                    "color": item["color"],
                    "qty": int(item["qty"]),
                    "unit_price_paise": int(item["unit_price_paise"]),
                    "line_total_paise": int(item["line_total_paise"]),
                }
                for item in items
            ],
        }

    def get_invoice(self, invoice_id: int) -> dict:
        with self._read() as conn:
            return self._load_invoice(conn, invoice_id)

    def list_invoices(self, status: str | None = None, limit: int = 50) -> list[dict]:
        if status is not None and status not in ("paid", "void"):
            raise AppError(400, "invalid_request", "'status' must be 'paid' or 'void'.")
        limit = max(1, min(int(limit), 200))
        sql = "SELECT * FROM invoices"
        params: list[object] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        with self._read() as conn:
            rows = conn.execute(sql, params).fetchall()
            counts: dict[int, tuple[int, int]] = {}
            if rows:
                ids = [int(row["id"]) for row in rows]
                marks = ",".join("?" for _ in ids)
                for extra in conn.execute(
                    f"SELECT invoice_id, SUM(qty) AS units, COUNT(*) AS lines FROM invoice_items"
                    f" WHERE invoice_id IN ({marks}) GROUP BY invoice_id",
                    ids,
                ).fetchall():
                    counts[int(extra["invoice_id"])] = (int(extra["units"]), int(extra["lines"]))
        out = []
        for row in rows:
            units, lines = counts.get(int(row["id"]), (0, 0))
            out.append({
                "id": int(row["id"]),
                "number": row["number"],
                "source": row["source"],
                "status": row["status"],
                "subtotal_paise": int(row["subtotal_paise"]),
                "discount_paise": int(row["discount_paise"]),
                "total_paise": int(row["total_paise"]),
                "customer_name": row["customer_name"],
                "customer_email": row["customer_email"],
                "notes": row["notes"],
                "created_at": row["created_at"],
                "voided_at": row["voided_at"],
                "item_count": units,
                "line_count": lines,
            })
        return out

    def create_order(self, payload: object, *, mode: str = "safe", race_delay: float = 0.15) -> dict:
        if mode == "naive":
            return self._create_order_naive(payload, race_delay=race_delay)
        if mode != "safe":
            raise ValueError(f"unknown order mode: {mode}")
        if not isinstance(payload, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        key_raw = payload.get("idempotency_key")
        if key_raw is not None and (not isinstance(key_raw, str) or not key_raw.strip() or len(key_raw.strip()) > 80):
            raise AppError(400, "invalid_request", "'idempotency_key' must be a short non-empty string.")
        key = key_raw.strip() if isinstance(key_raw, str) else None
        customer = self._customer_fields(payload, "")
        with self._write() as conn:
            if key is not None:
                existing = conn.execute("SELECT id FROM invoices WHERE idempotency_key = ?", (key,)).fetchone()
                if existing is not None:
                    return {"invoice": self._load_invoice(conn, int(existing["id"])), "replayed": True}
            items, subtotal = self._price_lines(conn, payload)
            invoice_id = self._commit_sale(
                conn, source="storefront", payload=payload, items=items, subtotal=subtotal, discount=0,
                total=subtotal, customer=customer, idempotency_key=key,
            )
            invoice = self._load_invoice(conn, invoice_id)
        return {"invoice": invoice, "replayed": False}

    def _create_order_naive(self, payload: object, *, race_delay: float = 0.15) -> dict:
        if not isinstance(payload, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        customer = self._customer_fields(payload, "")
        with self._read() as conn:
            items, subtotal = self._price_lines(conn, payload)
            for item in items:
                row = conn.execute("SELECT name, stock FROM products WHERE id = ?", (item["product_id"],)).fetchone()
                available = int(row["stock"])
                if available < item["qty"]:
                    raise AppError(
                        409,
                        "insufficient_stock",
                        f"Only {available} left of {row['name']}, but {item['qty']} were requested.",
                        {"items": [{"product_id": item["product_id"], "name": row["name"], "requested": item["qty"], "available": available}]},
                    )
        if race_delay > 0:
            time.sleep(race_delay)
        now = now_iso()
        with self._write() as conn:
            invoice_id = self._insert_invoice(
                conn, source="storefront", items=items, subtotal=subtotal, discount=0, total=subtotal,
                customer=customer, idempotency_key=None,
            )
            for item in items:
                conn.execute(
                    "UPDATE products SET stock = stock - ?, updated_at = ? WHERE id = ?",
                    (item["qty"], now, item["product_id"]),
                )
            self._record_sale_movements(conn, invoice_id, items, now)
            invoice = self._load_invoice(conn, invoice_id)
        return {"invoice": invoice, "replayed": False}

    def create_manual_invoice(self, payload: object) -> dict:
        if not isinstance(payload, dict):
            raise AppError(400, "invalid_request", "Request body must be a JSON object.")
        customer = self._customer_fields(payload, "Walk-in customer")
        discount = _int(payload, "discount_paise", minimum=0, default=0)
        with self._write() as conn:
            items, subtotal = self._price_lines(conn, payload)
            if discount > subtotal:
                raise AppError(400, "invalid_request", "'discount_paise' cannot exceed the subtotal.")
            total = subtotal - discount
            invoice_id = self._commit_sale(
                conn, source="manual", payload=payload, items=items, subtotal=subtotal, discount=discount,
                total=total, customer=customer, idempotency_key=None,
            )
            invoice = self._load_invoice(conn, invoice_id)
        return invoice

    def void_invoice(self, invoice_id: int) -> dict:
        now = now_iso()
        with self._write() as conn:
            row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            if row is None:
                raise AppError(404, "invoice_not_found", f"No invoice with id {invoice_id}.")
            if row["status"] == "void":
                raise AppError(409, "already_void", f"{row['number']} is already void.")
            items = conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ?", (invoice_id,)).fetchall()
            conn.execute("UPDATE invoices SET status = 'void', voided_at = ? WHERE id = ?", (now, invoice_id))
            for item in items:
                qty = int(item["qty"])
                conn.execute(
                    "UPDATE products SET stock = stock + ?, updated_at = ? WHERE id = ?",
                    (qty, now, item["product_id"]),
                )
                balance = int(conn.execute("SELECT stock FROM products WHERE id = ?", (item["product_id"],)).fetchone()["stock"])
                conn.execute(
                    "INSERT INTO stock_movements (product_id, delta, reason, note, invoice_id, balance_after, created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (item["product_id"], qty, "void", f"Voided {row['number']}", invoice_id, balance, now),
                )
            invoice = self._load_invoice(conn, invoice_id)
        return invoice

    # -- owner overview -----------------------------------------------------

    def overview(self) -> dict:
        today = today_utc()
        with self._read() as conn:
            paid = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(total_paise), 0) AS total, COALESCE(SUM(discount_paise), 0) AS disc"
                " FROM invoices WHERE status = 'paid'"
            ).fetchone()
            voided = conn.execute("SELECT COUNT(*) AS n FROM invoices WHERE status = 'void'").fetchone()["n"]
            units = conn.execute(
                "SELECT COALESCE(SUM(ii.qty), 0) AS n FROM invoice_items ii JOIN invoices i ON i.id = ii.invoice_id"
                " WHERE i.status = 'paid'"
            ).fetchone()["n"]
            products = conn.execute("SELECT * FROM products WHERE active = 1").fetchall()
            total_sales = int(paid["total"])
            paid_count = int(paid["n"])
            units_sold = int(units)
            inventory_value = sum(int(row["price_paise"]) * max(0, int(row["stock"])) for row in products)
            low_stock = [
                {"id": row["id"], "name": row["name"], "stock": int(row["stock"]), "low_stock": int(row["low_stock"])}
                for row in products if int(row["stock"]) <= int(row["low_stock"])
            ]
            low_stock.sort(key=lambda item: (item["stock"], item["name"]))
            top_sellers = [
                {
                    "product_id": row["product_id"],
                    "name": row["name"],
                    "units": int(row["units"]),
                    "revenue_paise": int(row["revenue"]),
                }
                for row in conn.execute(
                    "SELECT ii.product_id AS product_id, MAX(ii.name) AS name, SUM(ii.qty) AS units,"
                    " SUM(ii.line_total_paise) AS revenue FROM invoice_items ii"
                    " JOIN invoices i ON i.id = ii.invoice_id WHERE i.status = 'paid'"
                    " GROUP BY ii.product_id ORDER BY units DESC, revenue DESC, ii.product_id ASC LIMIT 5"
                ).fetchall()
            ]
            day_rows = conn.execute(
                "SELECT substr(created_at, 1, 10) AS day, SUM(total_paise) AS total, COUNT(*) AS n FROM invoices"
                " WHERE status = 'paid' AND substr(created_at, 1, 10) <= ? GROUP BY day",
                (today,),
            ).fetchall()
            by_day = {row["day"]: (int(row["total"]), int(row["n"])) for row in day_rows}
            base = datetime.now(timezone.utc).date()
            sales_last_7_days = []
            for offset in range(6, -1, -1):
                day = (base - timedelta(days=offset)).isoformat()
                day_total, day_count = by_day.get(day, (0, 0))
                sales_last_7_days.append({"date": day, "total_paise": day_total, "invoices": day_count})
            recent_rows = conn.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 5").fetchall()
            recent_movements = conn.execute(
                "SELECT m.*, p.name AS product_name FROM stock_movements m LEFT JOIN products p ON p.id = m.product_id"
                " ORDER BY m.id DESC LIMIT 8"
            ).fetchall()
        recent_invoices = [
            {
                "id": int(row["id"]),
                "number": row["number"],
                "source": row["source"],
                "status": row["status"],
                "total_paise": int(row["total_paise"]),
                "customer_name": row["customer_name"],
                "created_at": row["created_at"],
            }
            for row in recent_rows
        ]
        return {
            "total_sales_paise": total_sales,
            "paid_invoices": paid_count,
            "void_invoices": int(voided),
            "units_sold": units_sold,
            "average_order_paise": int(round(total_sales / paid_count)) if paid_count else 0,
            "discounts_paise": int(paid["disc"]),
            "inventory_value_paise": inventory_value,
            "total_products": len(products),
            "total_units_in_stock": sum(max(0, int(row["stock"])) for row in products),
            "low_stock_count": len(low_stock),
            "low_stock": low_stock,
            "sales_last_7_days": sales_last_7_days,
            "top_sellers": top_sellers,
            "recent_invoices": recent_invoices,
            "recent_movements": [self._movement_dict(row) for row in recent_movements],
            "generated_at": now_iso(),
        }
