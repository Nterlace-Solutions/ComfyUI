#!/usr/bin/env python3
"""Labelled contact sheet and region addressing for regional edits.

Pixel coordinates cannot be eyeballed on a 7680px canvas, so regions are named
by grid cell instead: columns A onward, rows 1 onward, matching the pass-B tile
grid exactly.
"""
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_tiles as bt  # noqa: E402

_CELL = re.compile(r"^([A-Za-z])(\d+)$")
_RAW = re.compile(r"^\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*\d+\s*$")

GRID_COLOUR = (255, 220, 0, 200)


def cell_label(col: int, row: int) -> str:
    return f"{chr(ord('A') + col)}{row + 1}"


def _cell_origin(
    token: str, width: int, height: int, tile: int, overlap: int
) -> tuple[int, int]:
    m = _CELL.match(token.strip())
    if not m:
        raise ValueError(f"bad cell {token!r}; expected e.g. C2")
    col = ord(m.group(1).upper()) - ord("A")
    row = int(m.group(2)) - 1
    xs, ys = bt.tile_grid(width, height, tile, overlap)
    if not (0 <= col < len(xs)) or not (0 <= row < len(ys)):
        raise ValueError(
            f"cell {token!r} out of range; grid is "
            f"{cell_label(0, 0)}..{cell_label(len(xs) - 1, len(ys) - 1)}"
        )
    return xs[col], ys[row]


def parse_region(
    spec: str, width: int, height: int, tile: int = bt.TILE, overlap: int = bt.OVERLAP
) -> tuple[int, int, int, int]:
    """Resolve a region spec to (x, y, w, h), clamped to the canvas.

    Accepts a cell ("C2"), a span ("C2-D3"), or raw "x,y,w,h".
    """
    spec = spec.strip()
    if _RAW.match(spec):
        x, y, w, h = (int(p) for p in spec.split(","))
        return x, y, min(w, width - x), min(h, height - y)

    if "-" in spec:
        a, b = spec.split("-", 1)
        ax, ay = _cell_origin(a, width, height, tile, overlap)
        bx, by = _cell_origin(b, width, height, tile, overlap)
        x0, y0 = min(ax, bx), min(ay, by)
        x1 = min(max(ax, bx) + tile, width)
        y1 = min(max(ay, by) + tile, height)
        return x0, y0, x1 - x0, y1 - y0

    x, y = _cell_origin(spec, width, height, tile, overlap)
    return x, y, min(tile, width - x), min(tile, height - y)


def contact_sheet(
    img: Image.Image,
    out_path: Path,
    tile: int = bt.TILE,
    overlap: int = bt.OVERLAP,
    long_side: int = 1920,
) -> Path:
    """Write a downscaled copy with the tile grid drawn and cells labelled."""
    width, height = img.size
    xs, ys = bt.tile_grid(width, height, tile, overlap)
    scale = long_side / width
    sheet = img.resize(
        (long_side, max(1, round(height * scale))), Image.LANCZOS
    ).convert("RGB")
    draw = ImageDraw.Draw(sheet, "RGBA")
    size = max(14, round(28 * scale * 4))
    try:
        font = ImageFont.truetype(
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf", size
        )
    except OSError:
        font = ImageFont.load_default()

    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            sx, sy = round(x * scale), round(y * scale)
            sw, sh = round(tile * scale), round(tile * scale)
            draw.rectangle(
                [sx, sy, min(sx + sw, sheet.size[0] - 1),
                 min(sy + sh, sheet.size[1] - 1)],
                outline=GRID_COLOUR, width=2,
            )
            draw.rectangle(
                [sx + 4, sy + 4, sx + 12 + size * 2, sy + 12 + size], fill=(0, 0, 0, 170)
            )
            draw.text(
                (sx + 8, sy + 6), cell_label(i, j), fill=(255, 220, 0, 255), font=font
            )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "JPEG", quality=88)
    return out_path
