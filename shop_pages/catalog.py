"""The store content: loaded from store.json (or the file named by VASTRA_STORE)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

STORE_FILE = Path(os.environ.get("VASTRA_STORE") or Path(__file__).resolve().parent.parent / "store.json")
STORE: dict = json.loads(STORE_FILE.read_text(encoding="utf-8"))

STORE_ID: str = STORE["id"]
STORE_NAME: str = STORE["name"]
FREE_SHIPPING: int = STORE["freeShippingOver"]



def _rgb(colour: str) -> tuple[int, ...]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def recolour(svg: str, old: str, new: str) -> str:
    """Repaint a drawing: the main colour and its close shades move to the new colour."""
    base, target = _rgb(old), _rgb(new)
    flip = -1 if sum(target) < 200 else 1  # on very dark colours, details get lighter instead of darker

    def paint(match: re.Match) -> str:
        shift = [a - b for a, b in zip(_rgb(match.group(0)), base)]
        if sum(abs(part) for part in shift) > 130:
            return match.group(0)
        return "#" + "".join(f"{min(max(t + flip * part, 0), 255):02x}" for t, part in zip(target, shift))

    def shape(match: re.Match) -> str:
        ground_shadow = re.match(r"<ellipse\b[^>]*\bcy=['\"]6\d\d", match.group(0))
        return match.group(0) if ground_shadow else re.sub(r"#[0-9a-fA-F]{6}\b", paint, match.group(0))

    # The first shape is the background, which stays as it is.
    head, mark, rest = svg.partition("/>")
    return head + mark + re.sub(r"<[^>]*>", shape, rest)


NO_PHOTO = "no-photo.svg"  # shown until the owner uploads a photo
SVG_ASSETS: dict[str, str] = {NO_PHOTO: (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 750"><rect width="600" height="750" fill="#efe6d8"/>'
    '<rect x="180" y="265" width="240" height="190" rx="18" fill="none" stroke="#a89a80" stroke-width="12"/>'
    '<circle cx="250" cy="330" r="22" fill="#a89a80"/>'
    '<path d="M196 440 L280 365 L330 410 L365 380 L405 440 Z" fill="#a89a80"/></svg>\n'
)}
PRODUCTS: list[dict] = []
for _item in STORE["products"]:
    _colors = []
    for _index, _color in enumerate(_item["colors"]):
        _name = f"{_item['id']}.svg" if _index == 0 else f"{_item['id']}-{_index + 1}.svg"
        _first = _item["colors"][0]["hex"]
        if _index and _first.lower() not in _item["svg"].lower():
            _colors.append(_color)  # nothing to repaint: this colour shows the main drawing
            continue
        SVG_ASSETS[_name] = (recolour(_item["svg"], _first, _color["hex"]) if _index else _item["svg"]) + "\n"
        _colors.append({**_color, "image": f"assets/{_name}"})
    PRODUCTS.append({**{key: value for key, value in _item.items() if key not in ("svg", "stock", "lowStock")},
                     "colors": _colors, "image": f"assets/{_item['id']}.svg"})
SEED_STOCK: dict[str, tuple[int, int]] = {item["id"]: (item["stock"], item["lowStock"]) for item in STORE["products"]}
CATEGORIES: list[str] = list(dict.fromkeys(item["category"] for item in PRODUCTS))
RING_IDS: list[str] = [item["id"] for item in PRODUCTS[:6]]
LOOKBOOK_IDS: list[str] = [item["id"] for item in PRODUCTS[:5]]


def product_by_id(product_id: str) -> dict:
    return next(item for item in PRODUCTS if item["id"] == product_id)
