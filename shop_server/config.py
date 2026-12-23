"""Shared paths, defaults and time helpers for the store."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from shop_pages.catalog import STORE_ID

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "shop-data"
QA_DIR = BASE_DIR / "shop-qa"
SITE_DIR = BASE_DIR / "web" / "storefront"
DASHBOARD_DIR = BASE_DIR / "web" / "dashboard"
DB_NAME = f"{STORE_ID}.db"  # each store keeps its own stock and invoices
PASSCODE_FILE = "owner-passcode.txt"

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8030
QA_PORT = 8130
SESSION_HOURS = 12
LOW_STOCK_DEFAULT = 5
STAGES = (1, 2, 3)
PBKDF2_ITERATIONS = 120_000
PAGE_LIMIT_MAX = 200


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()
