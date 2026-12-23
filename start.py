"""One command for everything.

python start.py                          open the shop and dashboard (offers to build a new store)
python start.py "a small tea shop"       let the agents build that store, then open it
python start.py --reset                  go back to the sample store
python start.py --use FILE                test a saved draft from runs/ and open it, without calling the AI
python start.py --check                  test the current shop and dashboard
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG, STORE, SAMPLE = ROOT / "config.txt", ROOT / "store.json", ROOT / "store.sample.json"


def module(*args: str) -> int:
    return subprocess.run([sys.executable, "-X", "utf8", "-m", *args], cwd=ROOT).returncode


def has_key() -> bool:
    from agent.settings import load
    try:
        load(CONFIG)
        return True
    except SystemExit:
        return False


def install(source: Path) -> None:
    """Make source the current store. The old one keeps its own database file."""
    shutil.copyfile(source, STORE)
    if module("shop_server.release", "--write"):
        raise SystemExit("Could not build the store.")


def build(brief: str) -> None:
    from agent.llm import LLM
    from agent.loop import run
    from agent.settings import load

    out = ROOT / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S")
    report = run(brief, LLM(load(CONFIG)), out)
    tokens = report["tokens"]
    print(f"\nVerdict: {report['verdict']} | rounds: {len(report['rounds'])} | "
          f"tokens: {tokens['input']} in, {tokens['output']} out | report: {out / 'report.json'}")
    if report["verdict"] != "approved":
        if report.get("stopped"):
            print(f"Reason : {report['stopped'][:300]}")
        raise SystemExit("The store was not approved, so nothing was changed.")
    install(out / "store.json")


def use(draft: Path) -> None:
    from agent.gate import audit, check

    try:
        gaps = check(json.loads(draft.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise SystemExit(f"Could not read {draft}: {error}")
    for gap in gaps:
        print(f"[{gap['severity']}] {gap['check']}: {gap['issue']}")
    passed, details = (False, "Content was blocked.") if gaps else audit(draft)
    print(details)
    if not passed:
        raise SystemExit("The Verifier blocked this draft, so nothing was changed.")
    print("Verifier: APPROVED.")
    install(draft)


def free_port(first: int) -> int:
    """Skip ports that are in use, for example by a shop left open in another window."""
    for port in range(first, first + 20):
        with socket.socket() as probe:
            probe.settimeout(0.5)
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit(f"Ports {first} to {first + 19} are all in use. Close another copy or use --port.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("brief", nargs="?", default="", help="what kind of store to build")
    parser.add_argument("--port", type=int, default=8030)
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--use", metavar="FILE", help="use a saved draft, such as runs/<time>/round-1.json")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-open", action="store_true", help="do not open or start the site")
    args = parser.parse_args()

    if not CONFIG.exists():
        shutil.copyfile(ROOT / "config.example.txt", CONFIG)
        print("Created config.txt. Add your API key there to build your own store.")
    if args.check:
        return module("shop_server.release")
    if args.reset:
        install(SAMPLE)
    if args.use:
        use(Path(args.use))
    brief = args.brief.strip()
    if not brief and not args.reset and not args.use and not args.no_open and sys.stdin.isatty() and has_key():
        brief = input("What store should the agents build? (Enter = open the current one): ").strip()
    if brief:
        build(brief)
    if args.no_open:
        return 0
    port = free_port(args.port)
    if port != args.port:
        print(f"Port {args.port} is in use, so this copy uses {port}.")
    timer = threading.Timer(2, webbrowser.open, [f"http://localhost:{port}/"])
    timer.daemon = True
    timer.start()
    print("Press Ctrl+C to stop.")
    try:
        return module("shop_server.server", "--host", "127.0.0.1", "--port", str(port))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
