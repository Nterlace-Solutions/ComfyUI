#!/usr/bin/env python3
"""Detect Ideogram 4 'Image blocked by safety filter' refusal cards.

Ideogram 4 has a built-in safety filter that, when it (often falsely) trips,
replaces the output with a flat mid-grey card reading "Image blocked by safety
filter". This detects that card via two independent signals:

  1. Grey-card signature: a near-uniform mid-grey image (real scenes are dark
     with bright accents, mean<40; the refusal card is mean~112, std<20).
  2. OCR backstop: tesseract reads the refusal text off the card.

Used by the driver (to discard + re-roll) and the gallery (to never display one).
"""
import shutil
import statistics
import subprocess
from pathlib import Path

from PIL import Image

BLOCK_WORDS = ("blocked", "safety filter", "safety", "satary", "sotaty", "safaty")


def _tesseract_bin() -> str | None:
    """Locate tesseract even under a restricted PATH (launchd / isolated venv)."""
    found = shutil.which("tesseract")
    if found:
        return found
    for cand in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract"):
        if Path(cand).exists():
            return cand
    return None


def _grey_card(path: Path) -> bool:
    im = Image.open(path).convert("L")
    px = list(im.tobytes())
    if not px:
        return False
    mean = sum(px) / len(px)
    sd = statistics.pstdev(px)
    # Flat mid-grey rectangle: real photos/art are far darker or far more varied.
    return 85 <= mean <= 175 and sd < 20


def _ocr_hit(path: Path) -> bool:
    tess = _tesseract_bin()
    if not tess:
        return False
    try:
        out = subprocess.run(
            [tess, str(path), "stdout", "--psm", "6"],
            capture_output=True, encoding="utf-8", errors="ignore", timeout=30,
        ).stdout.lower()
    except Exception:
        return False
    return any(w in out for w in BLOCK_WORDS)


def is_blocked(path) -> bool:
    """True if the image is an Ideogram safety-refusal card. Fails open (False)."""
    path = Path(path)
    try:
        if _grey_card(path):
            return True
        return _ocr_hit(path)
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(f"{'BLOCKED' if is_blocked(p) else 'clean  '}  {p}")
