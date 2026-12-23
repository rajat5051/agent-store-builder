"""The Verifier's release gate. Plain code, no model: the only thing that can pass a store.

check() validates the store.json content the Coder model wrote.
audit() builds the shop and dashboard from it and tests them on a private server.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
HEX = re.compile(r"#[0-9a-fA-F]{6}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
SVG_ATTRS = {
    "viewBox", "d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "points",
    "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "opacity",
    "fill-opacity", "stroke-opacity", "fill-rule", "transform",
}
AUDIT_TIMEOUT = 180
CREAM = "#f5eee2"


def _contrast(a: str, b: str) -> float:
    def light(colour: str) -> float:
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b_
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _svg_problem(svg: object) -> str:
    if not isinstance(svg, str) or not 80 <= len(svg) <= 6000:
        return "must be an SVG string of 80 to 6000 characters"
    if "<!" in svg or "<?" in svg:
        return "must not contain declarations or comments"
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as error:
        return f"is not valid XML ({error})"
    if root.tag != SVG_NS + "svg":
        return 'must be an <svg> with xmlns="http://www.w3.org/2000/svg"'
    if root.get("viewBox") != "0 0 600 750":
        return 'must use viewBox="0 0 600 750"'
    for node in root.iter():
        if str(node.tag).removeprefix(SVG_NS) not in SVG_TAGS:
            return f"uses a tag that is not allowed: {str(node.tag).removeprefix(SVG_NS)}"
        for name, value in node.attrib.items():
            if name not in SVG_ATTRS or "url(" in value.lower():
                return f"uses an attribute that is not allowed: {name}"
    return "" if len(list(root.iter())) >= 4 else "is too simple: draw the product with at least 3 shapes"


def check(store: object) -> list[dict]:
    """Return the gaps in a store. An empty list means the content is acceptable."""
    gaps: list[dict] = []

    def need(ok: bool, where: str, issue: str, severity: str = "major") -> None:
        if not ok:
            gaps.append({"check": where, "severity": severity, "issue": issue})

    def text(parent: object, key: str, where: str, longest: int) -> None:
        value = parent.get(key) if isinstance(parent, dict) else None
        ok = isinstance(value, str) and 0 < len(value.strip()) <= longest and not re.search(r'[<>"\n]', value)
        need(ok, f"{where}{key}", f"Plain text of 1 to {longest} characters, without < > or double quotes.")

    def items(parent: object, key: str, where: str, low: int, high: int) -> list:
        value = parent.get(key) if isinstance(parent, dict) else None
        ok = isinstance(value, list) and low <= len(value) <= high
        need(ok, f"{where}{key}", f"A list of {low} to {high} items.")
        return value if ok else []

    def number(value: object, low: int, high: int) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high

    if not isinstance(store, dict):
        return [{"check": "json", "severity": "blocker", "issue": "Reply with one JSON object."}]
    text(store, "name", "", 24)
    text(store, "tagline", "", 60)
    text(store, "description", "", 200)
    need(number(store.get("freeShippingOver"), 1, 1_000_000), "freeShippingOver", "A whole number of rupees.")
    theme = store.get("theme") if isinstance(store.get("theme"), dict) else {}
    for key, ratio in (("accent", 3.0), ("accentDark", 4.5)):
        value = theme.get(key)
        valid = isinstance(value, str) and bool(HEX.fullmatch(value))
        need(valid, f"theme.{key}", "A colour like #8e3f1f.", "blocker")
        if valid:
            need(_contrast(value, CREAM) >= ratio, f"theme.{key}",
                 f"Too light: needs {ratio}:1 contrast against {CREAM}. Use a darker colour.")
    hero, collection, story = store.get("hero"), store.get("collection"), store.get("story")
    text(hero, "eyebrow", "hero.", 50)
    text(hero, "text", "hero.", 220)
    text(collection, "title", "collection.", 60)
    text(collection, "text", "collection.", 220)
    text(story, "title", "story.", 60)
    text(story, "text", "story.", 400)
    for parent, key, where, low, high, longest in (
        (hero, "titleLines", "hero.", 2, 2, 24), (store, "highlights", "", 3, 3, 50), (story, "values", "story.", 3, 3, 90),
    ):
        for index, line in enumerate(items(parent, key, where, low, high)):
            text({"line": line}, "line", f"{where}{key}[{index}].", longest)
    for index, fact in enumerate(items(story, "facts", "story.", 4, 4)):
        text(fact, "label", f"story.facts[{index}].", 30)
        text(fact, "value", f"story.facts[{index}].", 12)

    products = items(store, "products", "", 8, 12)
    ids = []
    for index, item in enumerate(products):
        at = f"products[{index}]."
        if not isinstance(item, dict):
            need(False, at, "Must be an object.")
            continue
        slug = item.get("id")
        need(isinstance(slug, str) and bool(SLUG.fullmatch(slug)), at + "id", "A lowercase slug like masala-chai.", "blocker")
        ids.append(slug)
        text(item, "name", at, 40)
        text(item, "category", at, 24)
        text(item, "badge", at, 16)
        text(item, "description", at, 240)
        price, compare = item.get("price"), item.get("compareAt")
        need(number(price, 100, 1_000_000), at + "price", "A whole number of rupees, at least 100.")
        need(compare is None or (number(compare, 1, 1_000_000) and number(price, 1, 1_000_000) and compare > price),
             at + "compareAt", "null, or a whole number higher than price.")
        need(number(item.get("stock"), 5, 500), at + "stock", "A whole number from 5 to 500.")
        need(number(item.get("lowStock"), 1, 10), at + "lowStock", "A whole number from 1 to 10.")
        sizes = items(item, "sizes", at, 1, 6)
        for size in sizes:
            text({"size": size}, "size", at + "sizes.", 16)
        need(len({str(size) for size in sizes}) == len(sizes), at + "sizes", "Every size must be different.")
        for colour in items(item, "colors", at, 1, 4):
            text(colour, "name", at + "colors.", 24)
            value = colour.get("hex") if isinstance(colour, dict) else None
            need(isinstance(value, str) and bool(HEX.fullmatch(value)), at + "colors.hex", "A colour like #8e3f1f.")
        problem = _svg_problem(item.get("svg"))
        need(not problem, at + "svg", f"The drawing {problem}.", "blocker")
    need(len({str(i) for i in ids}) == len(ids), "products.id", "Every product id must be different.", "blocker")
    categories = {str(item.get("category")) for item in products if isinstance(item, dict)}
    need(not products or 2 <= len(categories) <= 7, "products.category", "Use 2 to 7 categories.")
    return gaps


def audit(store_file: Path) -> tuple[bool, str]:
    """Build and test the real shop and dashboard in a separate process."""
    env = {key: value for key, value in os.environ.items() if key not in ("LLM_API_KEY", "VASTRA_OWNER_PASSCODE")}
    env.update(VASTRA_STORE=str(Path(store_file).resolve()), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        result = subprocess.run([sys.executable, "-m", "shop_server.release"], cwd=ROOT, env=env, timeout=AUDIT_TIMEOUT,
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return False, f"The shop test did not finish within {AUDIT_TIMEOUT} seconds."
    return result.returncode == 0, (result.stdout + result.stderr[-1500:]).strip()
