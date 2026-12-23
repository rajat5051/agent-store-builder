"""Build the shop and dashboard from store.json, or test them without touching anything.

python -m shop_server.release           build in a temporary folder and run every gate
python -m shop_server.release --write   build into web/
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from shop_pages.catalog import STORE_NAME

from .admin_audit import audit_admin, evaluate_admin_gate
from .dashboard import build_dashboard
from .live_tests import run_live_suite
from .server import VastraServer
from .storefront import build_storefront
from .ui_audit import audit_ui, evaluate_ui_gate

TEST_PASSCODE = "release-audit-passcode"


def test() -> bool:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        shop, dashboard = Path(folder) / "shop", Path(folder) / "dashboard"
        build_storefront(3, shop)
        build_dashboard(3, dashboard)
        with VastraServer(data_dir=Path(folder) / "data", site_dir=shop, dashboard_dir=dashboard,
                          host="127.0.0.1", port=0, passcode=TEST_PASSCODE) as server:
            ui = audit_ui(shop, server.url)
            admin = audit_admin(server.store, dashboard, server.url)
            live = run_live_suite(server.url, shop, TEST_PASSCODE, server.store)
        for title, checks in (("Shop", ui), ("Dashboard", admin)):
            bad = [check for check in checks.values() if not check.ok]
            print(f"{title}: {len(checks) - len(bad)}/{len(checks)} checks passed")
            for check in bad:
                print(f"  FAILED {check.name}: {check.detail}")
        print(f"Live orders: {live['summary']}")
        return evaluate_ui_gate(2, ui).ok and evaluate_admin_gate(2, admin).ok and bool(live["ok"])


if __name__ == "__main__":
    if "--write" in sys.argv:
        build_storefront()
        build_dashboard()
        print(f"Built {STORE_NAME} into web/")
    else:
        raise SystemExit(0 if test() else 1)
