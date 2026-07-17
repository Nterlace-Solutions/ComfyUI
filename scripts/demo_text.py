#!/usr/bin/env python3
"""Render a demotivational TITLE + subtitle onto an image with PIL.

`render_demotivator(image_path, title, subtitle, mood)` composites a big all-caps
title and a smaller sarcastic subtitle beneath it onto the upper portion of the
image, over a subtle dark scrim for legibility. The image itself is rendered
sincerely (see demotivator_generate.py) — the caption supplies the irony.

Mood only styles typography/colour. Titles are always set in an elegant high-contrast
serif, uppercased; subtitles in a cleaner readable serif/sans.
"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

WHITE = (244, 240, 232, 255)
BOLD_WHITE = (255, 255, 255, 255)
GOLD = (227, 179, 65, 255)
MUTED = (214, 210, 200, 240)

MOODS = ["classic", "cinematic", "vintage", "stark"]

# ─── Mood → font pools (title = elegant serif caps; subtitle = clean & readable) ──
MOOD_FONTS = {
    "classic": {
        "title_fonts": [
            ("/System/Library/Fonts/Supplemental/Didot.ttc", "Didot"),
            ("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", "Bodoni 72"),
            ("/System/Library/Fonts/Supplemental/Hoefler Text.ttc", "Hoefler Text"),
        ],
        "sub_fonts": [
            ("/System/Library/Fonts/Supplemental/Baskerville.ttc", "Baskerville"),
            ("/System/Library/Fonts/Supplemental/Palatino.ttc", "Palatino"),
        ],
        "sub_color": MUTED,
        "title_track": 10,
        "sub_track": 2,
        "title_size_frac": 0.115,
        "sub_size_frac": 0.031,
        "sub_line_spacing": 1.32,
    },
    "cinematic": {
        "title_fonts": [
            ("/System/Library/Fonts/Supplemental/Trajan Pro.ttf", "Trajan Pro"),
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
            ("/System/Library/Fonts/Supplemental/Didot.ttc", "Didot"),
        ],
        "sub_fonts": [
            ("/System/Library/Fonts/Optima.ttc", "Optima"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
        ],
        "sub_color": WHITE,
        "title_track": 12,
        "sub_track": 2,
        "title_size_frac": 0.110,
        "sub_size_frac": 0.030,
        "sub_line_spacing": 1.35,
    },
    "vintage": {
        "title_fonts": [
            ("/System/Library/Fonts/Supplemental/Bodoni 72.ttc", "Bodoni 72"),
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
            ("/System/Library/Fonts/Supplemental/Marion.ttc", "Marion"),
        ],
        "sub_fonts": [
            ("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
            ("/System/Library/Fonts/Supplemental/Palatino.ttc", "Palatino"),
        ],
        "sub_color": (222, 205, 170, 240),
        "title_track": 9,
        "sub_track": 2,
        "title_size_frac": 0.108,
        "sub_size_frac": 0.031,
        "sub_line_spacing": 1.34,
    },
    "stark": {
        "title_fonts": [
            ("/System/Library/Fonts/Supplemental/Futura.ttc", "Futura"),
            ("/System/Library/Fonts/Optima.ttc", "Optima"),
            ("/System/Library/Fonts/HelveticaNeue.ttc", "Helvetica Neue"),
        ],
        "sub_fonts": [
            ("/System/Library/Fonts/Supplemental/Baskerville.ttc", "Baskerville"),
            ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next"),
        ],
        "sub_color": MUTED,
        "title_track": 14,
        "sub_track": 2,
        "title_size_frac": 0.100,
        "sub_size_frac": 0.030,
        "sub_line_spacing": 1.32,
    },
}


def _load_font(candidates, size):
    for path, _name in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _draw_tracked(draw, xy, text, font, fill, tracking, stroke_width=0, stroke_fill=None):
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill,
                  stroke_width=stroke_width, stroke_fill=stroke_fill)
        w = draw.textlength(ch, font=font)
        x += w + tracking
    return x - xy[0] - tracking


def _tracked_width(draw, text, font, tracking):
    if not text:
        return 0
    return sum(draw.textlength(c, font=font) for c in text) + tracking * (len(text) - 1)


def _wrap_tracked(draw, text, font, max_width, tracking):
    words = text.split()
    lines, current = [], []
    for word in words:
        test = " ".join(current + [word])
        if _tracked_width(draw, test, font, tracking) <= max_width or not current:
            current.append(word)
        else:
            lines.append(" ".join(current))
            current = [word]
    if current:
        lines.append(" ".join(current))
    return lines


def render_demotivator(image_path, title, subtitle, mood="classic"):
    """Composite a big all-caps TITLE + smaller subtitle onto the upper portion.

    Preserves PNG metadata. Returns True on success, False on any error.
    """
    cfg = MOOD_FONTS.get(mood, MOOD_FONTS["classic"])
    title = (title or "").upper()

    try:
        base = Image.open(image_path)
        meta = PngInfo()
        for k, v in (getattr(base, "text", {}) or {}).items():
            if isinstance(v, str):
                meta.add_text(k, v)
        base = base.convert("RGBA")
        W, H = base.width, base.height

        # --- Top scrim for legibility ---
        scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(scrim)
        scrim_h = int(H * 0.46)
        for y in range(scrim_h):
            t = y / scrim_h
            alpha = int(150 * (1 - t * t))
            sd.line([(0, y), (W, y)], fill=(0, 0, 0, alpha))
        base = Image.alpha_composite(base, scrim)
        draw = ImageDraw.Draw(base)

        margin_x = int(W * 0.08)
        max_text_w = W - 2 * margin_x

        # --- Title (big all-caps serif; shrink to fit one line where possible) ---
        title_track = cfg["title_track"]
        title_size = int(W * cfg["title_size_frac"])
        title_font = _load_font(cfg["title_fonts"], title_size)
        while _tracked_width(draw, title, title_font, title_track) > max_text_w and title_size > 24:
            title_size -= 3
            title_font = _load_font(cfg["title_fonts"], title_size)
        # If it still overflows (very long single word), wrap it.
        title_lines = _wrap_tracked(draw, title, title_font, max_text_w, title_track)
        title_line_h = int(title_size * 1.14)
        title_block_h = len(title_lines) * title_line_h

        # --- Subtitle (smaller, wrapped, readable) ---
        sub_track = cfg["sub_track"]
        sub_size = int(W * cfg["sub_size_frac"])
        sub_font = _load_font(cfg["sub_fonts"], sub_size)
        sub_lines = _wrap_tracked(draw, subtitle, sub_font, max_text_w, sub_track)
        while len(sub_lines) > 4 and sub_size > 14:
            sub_size -= 1
            sub_font = _load_font(cfg["sub_fonts"], sub_size)
            sub_lines = _wrap_tracked(draw, subtitle, sub_font, max_text_w, sub_track)
        sub_line_h = int(sub_size * cfg["sub_line_spacing"])
        sub_block_h = len(sub_lines) * sub_line_h

        # --- Layout: title + gap + subtitle, centred in the upper portion ---
        gap = int(H * 0.028)
        total_h = title_block_h + gap + sub_block_h
        upper_bottom = int(H * 0.42)
        block_y = (upper_bottom - total_h) // 2
        block_y = max(int(H * 0.05), block_y)

        # Stroke widths scale with type size so letters keep a crisp dark keyline
        # and stay legible over any background, light or dark.
        title_stroke = max(3, title_size // 18)
        sub_stroke = max(2, sub_size // 12)

        # Draw title lines (soft drop shadow for depth + dark outline for contrast)
        y = block_y
        for line in title_lines:
            lw = _tracked_width(draw, line, title_font, title_track)
            lx = (W - lw) // 2
            _draw_tracked(draw, (lx + 3, y + 3), line, title_font, (0, 0, 0, 150), title_track)
            _draw_tracked(draw, (lx, y), line, title_font, BOLD_WHITE, title_track,
                          stroke_width=title_stroke, stroke_fill=(0, 0, 0, 235))
            y += title_line_h

        # Draw subtitle lines
        y = block_y + title_block_h + gap
        for line in sub_lines:
            lw = _tracked_width(draw, line, sub_font, sub_track)
            lx = (W - lw) // 2
            _draw_tracked(draw, (lx, y), line, sub_font, cfg["sub_color"], sub_track,
                          stroke_width=sub_stroke, stroke_fill=(0, 0, 0, 215))
            y += sub_line_h

        base.convert("RGB").save(image_path, pnginfo=meta)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else None
    if p:
        t = sys.argv[2] if len(sys.argv) > 2 else "ELITISM"
        s = sys.argv[3] if len(sys.argv) > 3 else \
            "It's lonely at the top, but comforting to look down upon everyone at the bottom."
        m = sys.argv[4] if len(sys.argv) > 4 else "classic"
        print(f"render_demotivator = {render_demotivator(p, t, s, mood=m)}")
