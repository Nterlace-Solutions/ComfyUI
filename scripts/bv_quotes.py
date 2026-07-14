#!/usr/bin/env python3
"""Curated inspirational quotes for Binary Veritas images.

A vetted mix of Bible verses (with reference) and famous secular quotes (with
attribution). Kept short so Ideogram 4 renders the text crisply. Edit freely.
"""
import json
import random
from pathlib import Path

# Persisted shuffle-bag so the hourly launchd job (a fresh process each run)
# cycles through every quote before any repeat.
_BAG_STATE = Path(__file__).resolve().parent.parent / "logs" / "bv_quote_bag.json"

# Each entry: (quote_text, attribution). Keep quotes short for clean rendering.
QUOTES = [
    # --- Scripture ---
    ("Be strong and courageous.", "Joshua 1:9"),
    ("The Lord is my light and my salvation.", "Psalm 27:1"),
    ("I can do all things through Christ who strengthens me.", "Philippians 4:13"),
    ("Trust in the Lord with all your heart.", "Proverbs 3:5"),
    ("They who wait for the Lord shall renew their strength.", "Isaiah 40:31"),
    ("The truth will set you free.", "John 8:32"),
    ("Let your light shine before others.", "Matthew 5:16"),
    ("Be still, and know that I am God.", "Psalm 46:10"),
    ("Love is patient, love is kind.", "1 Corinthians 13:4"),
    ("This is the day the Lord has made.", "Psalm 118:24"),
    ("Your word is a lamp to my feet.", "Psalm 119:105"),
    ("Cast all your anxiety on Him.", "1 Peter 5:7"),
    ("With God all things are possible.", "Matthew 19:26"),
    ("Faith is the assurance of things hoped for.", "Hebrews 11:1"),
    ("Walk by faith, not by sight.", "2 Corinthians 5:7"),
    ("Do everything in love.", "1 Corinthians 16:14"),
    ("The joy of the Lord is your strength.", "Nehemiah 8:10"),
    ("He gives power to the faint.", "Isaiah 40:29"),
    ("Weeping may last a night, but joy comes in the morning.", "Psalm 30:5"),
    ("Seek first the kingdom of God.", "Matthew 6:33"),
    # --- Famous quotes (ancient / pre-1900 / public-domain sources only) ---
    # Modern public figures (Jobs, Einstein, Mandela, Gandhi, Oprah, Hemingway,
    # Tolkien, the Roosevelts, etc.) are omitted: their names render into the image
    # and are a known Ideogram safety-filter trigger. Quotes whose TEXT contains a
    # trigger word ("wound") are also omitted.
    ("What we think, we become.", "Buddha"),
    ("The mind is everything. What you think you become.", "Buddha"),
    ("The unexamined life is not worth living.", "Socrates"),
    ("Knowing yourself is the beginning of all wisdom.", "Aristotle"),
    ("The journey of a thousand miles begins with one step.", "Lao Tzu"),
    ("Out of difficulties grow miracles.", "Jean de La Bruyère"),
    ("Truth is the highest thing that man may keep.", "Geoffrey Chaucer"),
    ("Whatever you are, be a good one.", "Abraham Lincoln"),
    ("Hope is the thing with feathers.", "Emily Dickinson"),
    ("Simplicity is the ultimate sophistication.", "Leonardo da Vinci"),
    ("Light tomorrow with today.", "Elizabeth Barrett Browning"),
    ("Well done is better than well said.", "Benjamin Franklin"),
    ("Energy and persistence conquer all things.", "Benjamin Franklin"),
    ("Keep your face always toward the sunshine.", "Walt Whitman"),
    ("Fall seven times, stand up eight.", "Japanese Proverb"),
    ("Stars can't shine without darkness.", "Anonymous"),
]

# Large accurate quote bank (public-domain KJV verses) built by
# scripts/build_quote_bank.py. Merged with the curated list above and deduped,
# so the hourly routine can cycle 1000+ quotes without repeats. If the bank file
# is absent, the routine still works off the curated QUOTES alone.
_BANK_FILE = Path(__file__).resolve().parent / "bv_quote_bank.json"


def _load_all():
    combined = list(QUOTES)
    seen = {t.strip().lower() for t, _ in combined}
    try:
        for t, r in json.loads(_BANK_FILE.read_text()):
            key = t.strip().lower()
            if key not in seen:
                seen.add(key)
                combined.append((t, r))
    except Exception:
        pass
    return combined


# The full pool every picker draws from (curated + bank).
ALL_QUOTES = _load_all()


def pick(seed: int):
    """Return (text, attribution) deterministically for a given seed."""
    return ALL_QUOTES[seed % len(ALL_QUOTES)]


def pick_random():
    return random.choice(ALL_QUOTES)


def pick_next():
    """Return the next quote from a persisted shuffle-bag: every quote is used
    once before any repeats, and no quote repeats across a refill boundary.
    Falls back to pick_random on any state error."""
    try:
        data = json.loads(_BAG_STATE.read_text())
    except Exception:
        data = {}
    bag = data.get("bag") or []
    last = data.get("last")
    # drop any indices that no longer exist (quote list edited)
    bag = [i for i in bag if isinstance(i, int) and 0 <= i < len(ALL_QUOTES)]
    if not bag:
        bag = list(range(len(ALL_QUOTES)))
        random.shuffle(bag)
        if last is not None and len(bag) > 1 and bag[0] == last:
            bag[0], bag[-1] = bag[-1], bag[0]
    idx = bag.pop(0)
    try:
        _BAG_STATE.parent.mkdir(exist_ok=True)
        _BAG_STATE.write_text(json.dumps({"bag": bag, "last": idx}))
    except Exception:
        pass
    return ALL_QUOTES[idx]


if __name__ == "__main__":
    t, a = pick_next()
    print(f"{t} — {a}")
    print(f"({len(ALL_QUOTES)} quotes available)")
