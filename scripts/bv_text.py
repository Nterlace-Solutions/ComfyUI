#!/usr/bin/env python3
"""Render the quote and author onto a Binary Veritas image with PIL.

`render_quote(image_path, quote, source, mood)` composites the quote text and
author attribution onto the upper portion of the image using typography that
matches the visual mood of the scene.

Mood → Font mapping (all smooth, elegant, fancy fonts — no blocky fonts):
  1. inspirational: Elegant high-contrast serifs (Didot, Bodoni, Hoefler Text)
     — cinematic, refined, spacious tracking. Gold author accent.
  2. energetic: Clean refined sans-serifs (Optima, Avenir, Futura) — modern,
     confident, generous spacing. Bold white author.
  3. calm: Flowing scripts & calligraphy (Snell Roundhand, Zapfino, SignPainter,
     Apple Chancery) — graceful, airy, organic. Muted gold author.
  4. retro: Classic literary serifs (Palatino, Cochin, Baskerville, Marion,
     Trattatello) — vintage, warm, characterful. Warm gold author.

A subtle dark gradient at the top ensures text readability on any scene.
"""
import random
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter
from PIL.PngImagePlugin import PngInfo

GOLD = (227, 179, 65, 255)
WHITE = (244, 240, 232, 255)
MUTED_GOLD = (200, 160, 50, 240)
WARM_GOLD = (235, 195, 75, 255)
BOLD_WHITE = (255, 255, 255, 255)

# ─── Mood → Font pools (all smooth/elegant, no blocky fonts) ────────────────

MOOD_FONTS = {
    "inspirational": {
        "quote_fonts": [
            ("/System/Library/Fonts/Supplemental/Didot.ttc", "Didot"),
            ("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", "Bodoni 72"),
            ("/System/Library/Fonts/Supplemental/Hoefler Text.ttc", "Hoefler Text"),
            ("/System/Library/Fonts/Supplemental/Baskerville.ttc", "Baskerville"),
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
            ("/System/Library/Fonts/NewYork.ttf", "New York"),
        ],
        "author_fonts": [
            ("/System/Library/Fonts/Supplemental/Futura.ttc", "Futura"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
            ("/System/Library/Fonts/Supplemental/Palatino.ttc", "Palatino"),
        ],
        "author_color": GOLD,
        "tracking": 4,       # elegant spacious tracking
        "quote_size_frac": 0.058,
        "author_size_frac": 0.028,
        "line_spacing": 1.45,
        "italic_author": False,
    },
    "energetic": {
        "quote_fonts": [
            ("/System/Library/Fonts/Optima.ttc", "Optima"),
            ("/System/Library/Fonts/Avenir.ttc", "Avenir"),
            ("/System/Library/Fonts/Supplemental/Futura.ttc", "Futura"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
            ("/System/Library/Fonts/Supplemental/Galvji.ttc", "Galvji"),
        ],
        "author_fonts": [
            ("/System/Library/Fonts/Optima.ttc", "Optima"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
            ("/System/Library/Fonts/Supplemental/Futura.ttc", "Futura"),
        ],
        "author_color": BOLD_WHITE,
        "tracking": 2,       # clean, modern spacing
        "quote_size_frac": 0.055,
        "author_size_frac": 0.027,
        "line_spacing": 1.35,
        "italic_author": False,
    },
    "calm": {
        "quote_fonts": [
            ("/System/Library/Fonts/Supplemental/SnellRoundhand.ttc", "Snell Roundhand"),
            ("/System/Library/Fonts/Supplemental/Zapfino.ttf", "Zapfino"),
            ("/System/Library/Fonts/Supplemental/SignPainter.ttc", "SignPainter"),
            ("/System/Library/Fonts/Supplemental/Apple Chancery.ttf", "Apple Chancery"),
            ("/System/Library/Fonts/Supplemental/Savoye LET.ttc", "Savoye LET"),
            ("/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf", "Bradley Hand"),
        ],
        "author_fonts": [
            ("/System/Library/Fonts/Supplemental/SnellRoundhand.ttc", "Snell Roundhand"),
            ("/System/Library/Fonts/Supplemental/Apple Chancery.ttf", "Apple Chancery"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
        ],
        "author_color": MUTED_GOLD,
        "tracking": 3,       # airy, graceful
        "quote_size_frac": 0.050,  # slightly smaller — scripts are wide
        "author_size_frac": 0.026,
        "line_spacing": 1.55,
        "italic_author": True,
    },
    "retro": {
        "quote_fonts": [
            ("/System/Library/Fonts/Supplemental/Palatino.ttc", "Palatino"),
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
            ("/System/Library/Fonts/Supplemental/Baskerville.ttc", "Baskerville"),
            ("/System/Library/Fonts/Supplemental/Marion.ttc", "Marion"),
            ("/System/Library/Fonts/Supplemental/Trattatello.ttf", "Trattatello"),
            ("/System/Library/Fonts/Supplemental/Luminari.ttf", "Luminari"),
            ("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", "American Typewriter"),
        ],
        "author_fonts": [
            ("/System/Library/Fonts/Supplemental/Palatino.ttc", "Palatino"),
            ("/System/Library/Fonts/Supplemental/AmericanTypewriter.ttc", "American Typewriter"),
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
        ],
        "author_color": WARM_GOLD,
        "tracking": 2,
        "quote_size_frac": 0.054,
        "author_size_frac": 0.028,
        "line_spacing": 1.40,
        "italic_author": True,
    },
}


# ─── Quote font: always an elegant cursive script ──────────────────────────
# The quote is ALWAYS set in a fancy cursive script (chosen at random per render
# for variety), independent of the mood — the mood now only styles the author,
# scrim, and spacing. Zapfino is deliberately excluded: it overlaps and overflows
# at quote length. Author attribution keeps the mood's cleaner, readable font.
QUOTE_SCRIPT_FONTS = [
    ("/System/Library/Fonts/Supplemental/SnellRoundhand.ttc", "Snell Roundhand"),
    ("/System/Library/Fonts/Supplemental/Savoye LET.ttc", "Savoye LET"),
    ("/System/Library/Fonts/Supplemental/Apple Chancery.ttf", "Apple Chancery"),
    ("/System/Library/Fonts/Supplemental/SignPainter.ttc", "SignPainter"),
    ("/System/Library/Fonts/Supplemental/Brush Script.ttf", "Brush Script"),
]
QUOTE_SIZE_FRAC = 0.055     # scripts read well a touch larger; shrink loop caps overflow
QUOTE_TRACKING = 1          # minimal — preserve the cursive letter joins
QUOTE_LINE_SPACING = 1.5    # scripts have tall ascenders/descenders


def _load_font(candidates, size):
    """Try each font path; return the first that loads, else PIL default."""
    for path, name in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _choose_script_path(candidates):
    """Pick one existing font path at random from candidates (or None)."""
    existing = [p for p, _ in candidates if Path(p).exists()]
    return random.choice(existing) if existing else None


def _draw_tracked(draw, xy, text, font, fill, tracking, stroke_width=0, stroke_fill=None):
    """Draw text with letter-spacing (tracking). Returns total width drawn."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill,
                  stroke_width=stroke_width, stroke_fill=stroke_fill)
        w = draw.textlength(ch, font=font)
        x += w + tracking
    return x - xy[0] - tracking


def _tracked_width(draw, text, font, tracking):
    return sum(draw.textlength(c, font=font) for c in text) + tracking * (len(text) - 1)


def _wrap_tracked(draw, quote, font, max_width, tracking):
    """Word-wrap a quote to fit max_width with tracking. Returns list of lines."""
    words = quote.split()
    lines = []
    current = []
    for word in words:
        test = " ".join(current + [word])
        w = _tracked_width(draw, test, font, tracking)
        if w <= max_width or not current:
            current.append(word)
        else:
            lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))
    return lines


def render_quote(image_path, quote, source, mood="inspirational"):
    """Composite quote + author onto the upper third of the image.

    Uses mood-appropriate typography. Preserves PNG metadata. Returns True on success.
    """
    cfg = MOOD_FONTS.get(mood, MOOD_FONTS["inspirational"])

    try:
        base = Image.open(image_path)
        meta = PngInfo()
        for k, v in (getattr(base, "text", {}) or {}).items():
            if isinstance(v, str):
                meta.add_text(k, v)
        base = base.convert("RGBA")
        W, H = base.width, base.height

        # --- Create a subtle top scrim for text legibility ---
        scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        scrim_h = int(H * 0.44)
        for y in range(scrim_h):
            t = y / scrim_h
            alpha = int(130 * (1 - t * t))
            sd.line([(0, y), (W, y)], fill=(0, 0, 0, alpha))
        base = Image.alpha_composite(base, scrim)

        draw = ImageDraw.Draw(base)

        # --- Quote: always a random elegant cursive script (see QUOTE_SCRIPT_FONTS) ---
        quote_path = _choose_script_path(QUOTE_SCRIPT_FONTS)

        def _qfont(sz):
            if quote_path:
                try:
                    return ImageFont.truetype(quote_path, sz)
                except Exception:
                    pass
            return _load_font(cfg["quote_fonts"], sz)  # fall back to the mood font

        quote_font_size = int(W * QUOTE_SIZE_FRAC)
        quote_font = _qfont(quote_font_size)

        margin_x = int(W * 0.10)
        max_text_w = W - 2 * margin_x
        quote_tracking = QUOTE_TRACKING

        lines = _wrap_tracked(draw, quote, quote_font, max_text_w, quote_tracking)

        # Reduce font size if quote is too long (too many lines) — resize same face
        while len(lines) > 4 and quote_font_size > 16:
            quote_font_size -= 2
            quote_font = _qfont(quote_font_size)
            lines = _wrap_tracked(draw, quote, quote_font, max_text_w, quote_tracking)

        line_h = int(quote_font_size * QUOTE_LINE_SPACING)
        quote_block_h = len(lines) * line_h

        # --- Author text (keeps the mood's clean, readable font) ---
        author_tracking = cfg["tracking"]
        author_font_size = int(W * cfg["author_size_frac"])
        author_font = _load_font(cfg["author_fonts"], author_font_size)
        author_text = f"— {source}"
        author_w = _tracked_width(draw, author_text, author_font, author_tracking)
        author_h = author_font_size

        # Total block height: quote + gap + author
        gap = int(H * 0.025)
        total_block_h = quote_block_h + gap + author_h

        # Position: vertically centered in the upper third
        upper_third_bottom = int(H * 0.38)
        block_y = (upper_third_bottom - total_block_h) // 2
        block_y = max(int(H * 0.06), block_y)

        # Light per-glyph stroke — a thin dark keyline keeps the cursive readable
        # on light scenes without clogging the letter joins.
        quote_stroke = max(2, quote_font_size // 32)
        author_stroke = max(1, author_font_size // 16)

        # --- Draw quote lines with tracking ---
        for i, line in enumerate(lines):
            lw = _tracked_width(draw, line, quote_font, quote_tracking)
            lx = (W - lw) // 2
            ly = block_y + i * line_h
            # Soft shadow for depth
            _draw_tracked(draw, (lx + 2, ly + 2), line, quote_font,
                          (0, 0, 0, 150), quote_tracking)
            _draw_tracked(draw, (lx, ly), line, quote_font, WHITE, quote_tracking,
                          stroke_width=quote_stroke, stroke_fill=(0, 0, 0, 205))

        # --- Draw author ---
        ax = (W - author_w) // 2
        ay = block_y + quote_block_h + gap
        _draw_tracked(draw, (ax, ay), author_text, author_font,
                      cfg["author_color"], author_tracking,
                      stroke_width=author_stroke, stroke_fill=(0, 0, 0, 195))

        base.convert("RGB").save(image_path, pnginfo=meta)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else None
    if p:
        q = sys.argv[2] if len(sys.argv) > 2 else "The truth will set you free."
        s = sys.argv[3] if len(sys.argv) > 3 else "John 8:32"
        m = sys.argv[4] if len(sys.argv) > 4 else "inspirational"
        print(f"render_quote({p}, {q!r}, {s!r}, mood={m!r}) = {render_quote(p, q, s, mood=m)}")