#!/usr/bin/env python3
"""Binary Veritas logo: generate a default wordmark and stamp it onto images.

`ensure_logo()` writes assets/binary_veritas_logo.png if it does not exist (drop
your own transparent PNG there to override). `stamp(path)` composites that logo
onto a saved render at the bottom-centre, preserving the PNG's embedded metadata
(so the gallery still reads the quote).
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter
from PIL.PngImagePlugin import PngInfo

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
LOGO_PATH = ASSETS / "binary_veritas_logo.png"

GOLD = (227, 179, 65, 255)
WHITE = (244, 240, 232, 255)

_FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Futura.ttc",
    "/System/Library/Fonts/HelveticaNeue.ttc",
    "/System/Library/Fonts/Avenir.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]


def _font(size: int):
    for p in _FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _spaced_text(draw, xy, text, font, fill, tracking):
    """Draw text with letter spacing; return total width."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        w = draw.textlength(ch, font=font)
        x += w + tracking
    return x - xy[0] - tracking


def _text_width(draw, text, font, tracking):
    return sum(draw.textlength(c, font=font) for c in text) + tracking * (len(text) - 1)


def generate() -> None:
    """Render the default Binary Veritas logo to LOGO_PATH (2x then downscale)."""
    S = 2  # supersample
    W, H = 820 * S, 170 * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # --- hexagon mark with "BV" monogram ---
    cx, cy, r = 92 * S, H // 2, 70 * S
    hexagon = [(cx + r * math.cos(math.radians(60 * i)),
                cy + r * math.sin(math.radians(60 * i))) for i in range(6)]
    d.polygon(hexagon, outline=GOLD, width=6 * S)
    mono = _font(54 * S)
    bb = d.textbbox((0, 0), "BV", font=mono)
    d.text((cx - (bb[2] - bb[0]) / 2, cy - (bb[3] - bb[1]) / 2 - bb[1]),
           "BV", font=mono, fill=WHITE)

    # --- wordmark: BINARY (white) VERITAS (gold), letter-spaced ---
    word = _font(46 * S)
    track = 8 * S
    tx = 178 * S
    top = "BINARY VERITAS"
    # vertical centre
    wb = d.textbbox((0, 0), "BINARY", font=word)
    ty = cy - (wb[3] - wb[1]) / 2 - wb[1] - 14 * S
    x = _spaced_text(d, (tx, ty), "BINARY ", word, WHITE, track)
    _spaced_text(d, (tx + x, ty), "VERITAS", word, GOLD, track)
    # thin rule + tagline
    sub = _font(20 * S)
    rule_y = ty + (wb[3] - wb[1]) + 22 * S
    rule_w = _text_width(d, top, word, track)
    d.line([(tx, rule_y), (tx + rule_w, rule_y)], fill=(227, 179, 65, 150), width=2 * S)
    _spaced_text(d, (tx, rule_y + 10 * S), "TRUTH IN EVERY PIXEL", sub, (200, 196, 184, 220), 6 * S)

    # soft shadow so it reads on any background
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sa = img.split()[3].point(lambda a: int(a * 0.65))
    shadow.putalpha(sa)
    black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    black.putalpha(sa)
    black = black.filter(ImageFilter.GaussianBlur(5 * S))
    out = Image.alpha_composite(black, img)

    out = out.resize((W // S, H // S), Image.LANCZOS)
    ASSETS.mkdir(exist_ok=True)
    out.save(LOGO_PATH)


def ensure_logo() -> None:
    if not LOGO_PATH.exists():
        generate()


def stamp(image_path, width_frac: float = 0.14, margin_frac: float = 0.022,
          opacity: float = 0.5) -> bool:
    """Composite the logo as a small bottom-left watermark, preserving PNG metadata."""
    ensure_logo()
    try:
        base = Image.open(image_path)
        meta = PngInfo()
        for k, v in (getattr(base, "text", {}) or {}).items():
            if isinstance(v, str):
                meta.add_text(k, v)
        base = base.convert("RGBA")
        logo = Image.open(LOGO_PATH).convert("RGBA")

        target_w = int(base.width * width_frac)
        scale = target_w / logo.width
        logo = logo.resize((target_w, int(logo.height * scale)), Image.LANCZOS)
        if opacity < 1.0:
            a = logo.split()[3].point(lambda v: int(v * opacity))
            logo.putalpha(a)

        margin = int(base.width * margin_frac)
        x = margin
        y = base.height - logo.height - margin
        base.alpha_composite(logo, (x, y))
        base.convert("RGB").save(image_path, pnginfo=meta)
        return True
    except Exception:
        return False


def stamp_website(image_path, text: str = "Elgrandeartisto.com",
                  size_frac: float = 0.024, margin_frac: float = 0.028,
                  opacity: float = 0.62) -> bool:
    """Composite a small website credit line at the bottom-centre.

    Clean letter-spaced sans with a soft shadow so it reads on any background.
    Preserves the PNG's embedded metadata (so the gallery still reads the quote).
    """
    try:
        base = Image.open(image_path)
        meta = PngInfo()
        for k, v in (getattr(base, "text", {}) or {}).items():
            if isinstance(v, str):
                meta.add_text(k, v)
        base = base.convert("RGBA")
        W, H = base.width, base.height
        draw = ImageDraw.Draw(base)

        font = _font(int(W * size_frac))
        track = max(1, int(W * 0.003))
        tw = _text_width(draw, text, font, track)
        x = (W - tw) / 2
        margin = int(H * margin_frac)
        y = H - int(W * size_frac) - margin

        fill = (244, 240, 232, int(255 * opacity))
        shadow = (0, 0, 0, int(150 * opacity))
        _spaced_text(draw, (x + 1, y + 1), text, font, shadow, track)
        _spaced_text(draw, (x, y), text, font, fill, track)

        base.convert("RGB").save(image_path, pnginfo=meta)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    generate()
    print(f"wrote {LOGO_PATH}")
    for p in sys.argv[1:]:
        ok = stamp(p) and stamp_website(p)
        print(("stamped " if ok else "FAILED ") + p)
