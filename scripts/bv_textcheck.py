#!/usr/bin/env python3
"""Detect foreign text baked into a Demotivator render.

The scene prompt in demotivator_generate.py demands a wordless image, and the
overlay pipeline stamps text only in known bands. Text anywhere else is a defect
-- typically Ideogram rendering a corrupted safety-refusal card ("Image senced
by forl hactom") over a real scene. bv_blockcheck.py cannot catch that case: the
image is not a flat grey card, and the mangled words are absent from BLOCK_WORDS.

Two policies over one OCR core:

  has_any_text(path)   RAW, pre-overlay. Any confident text at all is foreign.
  foreign_text(path)   STAMPED, post-overlay. Text outside the stamped bands, or
                       text matching the refusal-card template.

Fails open like bv_blockcheck: when magick or tesseract is missing, the policies
report nothing and warn once, so a broken toolchain degrades detection rather
than halting poster production.

CLI exit contract (see main()):

  0  clean
  3  foreign text found -- the only status that rejects a render
  2  could not check (tools missing, OCR failed, usage error)
  *  any other non-zero means the interpreter or this script itself failed

`3` rather than `1` is deliberate: a Python that cannot even import this module
exits 1, and a shell caller that treated 1 as "foreign text found" would reject
every render on a toolchain fault instead of failing open.
"""
from __future__ import annotations

import difflib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

# White-text isolation. All stamped text and all Ideogram card text is
# near-white; without this, tesseract misses white text on a light sky entirely
# while still reading the small dark-backed footer.
THRESHOLD = "88%"

MIN_CONF = 60.0   # per-word tesseract confidence floor
MIN_WORDS = 2     # a lone word is OCR noise on a texture more often than not
SOLO_CONF = 80.0  # ...unless it is this confident
SOLO_LEN = 5      # ...and this long

# The dead band: the vertical strip the overlay pipeline never writes into, so a
# text line centred here is foreign by construction.
#
# BAND_TOP is an EMPIRICAL bound, not a derived one. demo_text.py:194-199 lays
# the title+subtitle block out as
#
#     block_y = max(int(H * 0.05), (int(H * 0.42) - total_h) // 2)
#
# The `max` clamp means the block is *not* bounded by 0.42H. Once total_h
# exceeds ~0.32H the clamp binds and the block starts at 0.05H, so its bottom is
# 0.05H + total_h -- which crosses 0.44H as soon as total_h > 0.39H. In the
# unclamped regime the bottom is 0.21H + total_h/2, which crosses 0.44H at
# total_h > 0.46H. Either way 0.42H is a bound on where the block is *centred*,
# never on where it ends.
#
# Today's titles are single words with short subtitles, so this is nowhere near
# reachable: the lowest legitimate line measured across the store is y_frac
# 0.278, against a 0.44 threshold -- a wide margin. bv_logo.py anchors both
# bottom stamps to the bottom edge (~0.95+), which sets BAND_BOTTOM.
#
# ROT MODE: a font, tracking, or subtitle-length change that grows total_h can
# push legitimate subtitle text past 0.44. Then EVERY candidate render for that
# title is flagged, ingest finds no clean render, and the title silently never
# reaches the store -- a WARN on stderr is the only symptom. If demo_text.py's
# layout constants change, re-measure with --check over the store and move
# BAND_TOP before shipping.
BAND_TOP = 0.44
BAND_BOTTOM = 0.92

CARD_TEMPLATE = "image blocked by safety filter"
CARD_RATIO = 0.45
CARD_SHAPE = re.compile(r"^image\s+\w+\s+by\s+\w+")

_warned = False


class Line(NamedTuple):
    y_frac: float    # vertical centre as a fraction of image height
    text: str
    n_words: int
    max_conf: float


def _bin(name: str) -> str | None:
    """Locate a CLI even under a restricted PATH (launchd / isolated venv)."""
    found = shutil.which(name)
    if found:
        return found
    for cand in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if Path(cand).exists():
            return cand
    return None


def _warn(msg: str) -> None:
    print(f"WARN bv_textcheck: {msg}", file=sys.stderr)


def _ocr_lines(path: Path) -> list[Line] | None:
    """OCR the high-luminance layer. None means 'could not check'."""
    global _warned
    magick, tess = _bin("magick"), _bin("tesseract")
    if not magick or not tess:
        if not _warned:
            _warn("magick or tesseract not found -- text check skipped")
            _warned = True
        return None

    try:
        pre = subprocess.run(
            [magick, str(path), "-colorspace", "Gray",
             "-threshold", THRESHOLD, "-negate", "png:-"],
            capture_output=True, timeout=60, check=True,
        ).stdout
        height = int(subprocess.run(
            [magick, "identify", "-format", "%h", str(path)],
            capture_output=True, timeout=30, check=True,
        ).stdout)
        tsv = subprocess.run(
            [tess, "stdin", "stdout", "--psm", "6", "tsv"],
            input=pre, capture_output=True, timeout=60, check=True,
        ).stdout.decode("utf-8", "replace")
    except Exception as e:
        _warn(f"OCR failed for {path}: {e}")
        return None

    if height <= 0:
        return None

    # tesseract TSV columns:
    # 0 level 1 page 2 block 3 par 4 line 5 word 6 left 7 top 8 width 9 height
    # 10 conf 11 text
    grouped: dict[tuple[str, str, str], list[tuple[str, float, float]]] = {}
    for row in tsv.splitlines()[1:]:
        col = row.split("\t")
        if len(col) < 12:
            continue
        word = col[11].strip()
        if not word:
            continue
        try:
            conf, top, word_h = float(col[10]), int(col[7]), int(col[9])
        except ValueError:
            continue
        if conf < MIN_CONF:
            continue
        grouped.setdefault((col[2], col[3], col[4]), []).append(
            (word, conf, top + word_h / 2)
        )

    lines = []
    for words in grouped.values():
        lines.append(Line(
            y_frac=sum(centre for _, _, centre in words) / len(words) / height,
            text=" ".join(w for w, _, _ in words),
            n_words=len(words),
            max_conf=max(c for _, c, _ in words),
        ))
    return lines


def _is_card(text: str) -> bool:
    """True if the line looks like Ideogram's refusal card, however mangled."""
    norm = " ".join(re.findall(r"[a-z]+", text.lower()))
    if CARD_SHAPE.match(norm):
        return True
    return difflib.SequenceMatcher(None, norm, CARD_TEMPLATE).ratio() >= CARD_RATIO


def _substantial(line: Line) -> bool:
    """Enough text to be deliberate rather than OCR noise on a texture."""
    if line.n_words >= MIN_WORDS:
        return True
    return line.max_conf >= SOLO_CONF and len(line.text) >= SOLO_LEN


def _foreign(lines: list[Line]) -> list[str]:
    out = []
    for line in lines:
        in_dead_band = (
            BAND_TOP < line.y_frac < BAND_BOTTOM and _substantial(line)
        )
        if in_dead_band or _is_card(line.text):
            out.append(line.text)
    return out


def foreign_text(path) -> list[str]:
    """Offending lines in a STAMPED render. Empty when clean or unchecked."""
    lines = _ocr_lines(Path(path))
    return [] if lines is None else _foreign(lines)


def has_any_text(path) -> bool:
    """True if a RAW pre-overlay render carries any text. Fails open (False)."""
    lines = _ocr_lines(Path(path))
    if lines is None:
        return False
    return any(_substantial(line) for line in lines)


def main(argv: list[str]) -> int:
    """CLI for shell callers.

    Exit contract:
      0  clean
      3  foreign text found -- the only status a caller should reject on
      2  could not check (tools missing, OCR failed, usage error)
      *  any other non-zero is the interpreter or this script failing, which a
         caller must treat as "could not check" and let the render through

    Foreign text is 3, not 1, so that a bare interpreter failure (exit 1) or a
    missing interpreter (exit 127) cannot masquerade as a detection and reject
    every render.

    Only the stamped policy gets a CLI surface; the raw policy's caller is
    Python and imports has_any_text directly.
    """
    paths = [a for a in argv if not a.startswith("--")]
    if "--check" not in argv or not paths:
        print("usage: bv_textcheck.py --check FILE [FILE ...]", file=sys.stderr)
        return 2

    flagged = unchecked = False
    for p in paths:
        lines = _ocr_lines(Path(p))
        if lines is None:
            unchecked = True
            continue
        for line in _foreign(lines):
            print(f"FLAG\t{p}\t{line}")
            flagged = True

    if flagged:
        return 3
    return 2 if unchecked else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
