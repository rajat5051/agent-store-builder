"""Copy the live database safely: python -m shop_server.backup [--data-dir DIR] [--keep 14]"""

from __future__ import annotations

import argparse
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA_DIR, DB_NAME, STORE_ID


def backup(data_dir: Path | str, keep: int = 14) -> Path:
    data_dir = Path(data_dir)
    source = data_dir / DB_NAME
    if not source.is_file():
        raise FileNotFoundError(f"no database at {source}")
    folder = data_dir / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"{STORE_ID}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S-%f}.db"
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    if keep > 0:
        for old in sorted(folder.glob(f"{STORE_ID}-*.db"))[:-keep]:
            old.unlink()
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=os.environ.get("VASTRA_DATA_DIR", str(DATA_DIR)))
    parser.add_argument("--keep", type=int, default=14)
    args = parser.parse_args()
    print(backup(args.data_dir, args.keep))
