#!/usr/bin/env python3
"""Curated demotivational pairs for the Demotivator poster series.

Each entry is (TITLE, SUBTITLE, SCENE_SUBJECT):
  - TITLE      : the big all-caps word (e.g. "ELITISM").
  - SUBTITLE   : the smaller sarcastic anti-motivational line underneath.
  - SCENE_SUBJECT : the literal subject gemma should render SINCERELY and epically
    (the irony lives in the caption, never in the image).

Original wording — kept short so the overlay reads clean. Keep every scene subject
wholesome and safe-for-work so the Ideogram safety filter never trips. Edit freely.
"""
import json
import random
from pathlib import Path

# Persisted shuffle-bag so the half-hourly launchd job (a fresh process each run)
# cycles through every pair before any repeat.
_BAG_STATE = Path(__file__).resolve().parent.parent / "logs" / "demo_quote_bag.json"

# (title, subtitle, scene_subject)
PAIRS = [
    ("ELITISM",
     "It's lonely at the top, but comforting to look down upon everyone at the bottom.",
     "a lone eagle soaring high above an endless sea of clouds"),
    ("AMBITION",
     "The harder you climb, the more spectacular the view of everything you gave up to get there.",
     "a distant climber on a vast mountain ridge at dawn"),
    ("MEDIOCRITY",
     "It takes far less effort, and most people won't notice the difference until it's too late.",
     "a wide field of identical golden wheat under a flat grey sky"),
    ("POTENTIAL",
     "Not everyone gets to be an astronaut. Some of us are here to make that comparison sting.",
     "a starry night sky above a quiet open plain"),
    ("PERSISTENCE",
     "The willingness to keep making the same mistake with renewed enthusiasm.",
     "a river carving slowly through a deep stone canyon"),
    ("TEAMWORK",
     "A few people doing all the work so the rest can share the credit.",
     "a long line of ants crossing a broad leaf"),
    ("DREAMS",
     "They feel so real until the alarm goes off and reality resumes.",
     "a hot-air balloon drifting alone over misty valleys at sunrise"),
    ("LEADERSHIP",
     "If you can convince enough people to follow, no one has to notice you're lost too.",
     "a single tree standing alone on a wide grassy hill"),
    ("PATIENCE",
     "The art of waiting so long that the thing you wanted stops mattering.",
     "a still lake perfectly mirroring a slow evening sky"),
    ("SUCCESS",
     "The brief moment between finishing one thing and being expected to do it again.",
     "a mountain summit cairn above a soft carpet of clouds"),
    ("OPPORTUNITY",
     "It only knocks once, usually while you're busy explaining why it never does.",
     "an open wooden door on a quiet path into a bright forest"),
    ("WISDOM",
     "Learning from your mistakes so you can be certain about brand-new ones.",
     "an ancient owl perched on a bare branch under the moon"),
    ("MOTIVATION",
     "The feeling that shows up right after the deadline, never a moment before.",
     "a long empty road stretching toward distant mountains"),
    ("INDIVIDUALITY",
     "Standing out just enough to be blamed, never enough to be thanked.",
     "one red autumn leaf resting among a bed of green ones"),
    ("PROGRESS",
     "Trading problems you understood for problems you don't, and calling it growth.",
     "a winding trail switching back up a foggy hillside"),
    ("CONFIDENCE",
     "The quiet certainty you feel right up until someone asks a follow-up question.",
     "a small sailboat alone on a wide calm ocean"),
    ("DEDICATION",
     "Doing something long past the point where anyone remembers why.",
     "a lighthouse standing steady against a grey rolling sea"),
    ("VISION",
     "Seeing exactly where you want to be, then staying precisely where you are.",
     "a wide desert of dunes under long soft evening shadows"),
    ("HOPE",
     "The last thing to leave, mostly because it never learned to read the room.",
     "a single wildflower growing from a crack in bare stone"),
    ("EXCELLENCE",
     "The standard you set on your best day and are judged by on every other.",
     "a snow-capped peak glowing under the first light of morning"),
    ("BALANCE",
     "The graceful act of disappointing everyone in equal measure.",
     "a smooth stone resting on the edge of a still pond"),
    ("GROWTH",
     "The uncomfortable stretch between who you were and who you'll still fall short of.",
     "a young sapling reaching upward in a wide open clearing"),
    ("FOCUS",
     "Ignoring everything that matters to perfect the one thing that doesn't.",
     "a hawk fixed in a steady hover against a pale sky"),
    ("TRADITION",
     "Doing the wrong thing for so long that stopping now would be embarrassing.",
     "an old stone bridge arching over a quiet river"),
    ("INNOVATION",
     "Taking something that already worked and adding steps to it.",
     "a field of tall grass bending together in a slow wind"),
    ("LEGACY",
     "What you leave behind, quietly repurposed the moment you're gone.",
     "a vast starry sky above a silent mountain range"),
    ("COMMITMENT",
     "The elegant trap of staying because leaving would admit you were wrong to start.",
     "a lone pine clinging to a windswept coastal cliff"),
    ("PLANNING",
     "The comforting ritual you perform instead of the thing itself.",
     "a winding road seen from high above rolling green hills"),
    ("CURIOSITY",
     "The reliable talent for finding out exactly what you were happier not knowing.",
     "a fox pausing at the edge of a misty morning meadow"),
    ("GRATITUDE",
     "Remembering to be thankful right after complaining about everything else.",
     "a warm sunrise breaking over a calm ocean horizon"),
    ("DISCIPLINE",
     "Choosing what you don't want now so you can resent it properly later.",
     "a single set of footprints crossing untouched fresh snow"),
    ("ACHIEVEMENT",
     "The trophy you chase for years and dust once a decade.",
     "a mountain valley opening wide beneath a break of sunlight"),
    ("PASSION",
     "The fire that burns brightest right up until the first inconvenience.",
     "a dramatic sky of glowing clouds over a distant ridge"),
    ("RESILIENCE",
     "Getting back up again, mostly because sitting down solved nothing either.",
     "tall grass standing upright after a passing rain"),
    ("SIMPLICITY",
     "The thing everyone admires and no one is willing to actually do.",
     "a single smooth pebble on a wide empty beach"),
    ("DESTINY",
     "The story you tell about the accidents that happened to work out.",
     "a trail vanishing over a hill toward a colorful horizon"),
]

# Optional external bank (same merge pattern as bv_quotes): drop a JSON list of
# [title, subtitle, scene_subject] triples here to grow the rotation. Absent = fine.
_BANK_FILE = Path(__file__).resolve().parent / "demo_quote_bank.json"


def _load_all():
    combined = list(PAIRS)
    seen = {t.strip().lower() for t, _, _ in combined}
    try:
        for row in json.loads(_BANK_FILE.read_text()):
            title, sub, subj = row[0], row[1], row[2]
            key = title.strip().lower()
            if key not in seen:
                seen.add(key)
                combined.append((title, sub, subj))
    except Exception:
        pass
    return combined


# The full pool every picker draws from (curated + optional bank).
ALL_PAIRS = _load_all()


def pick(seed: int):
    """Return (title, subtitle, scene_subject) deterministically for a seed."""
    return ALL_PAIRS[seed % len(ALL_PAIRS)]


def pick_random():
    return random.choice(ALL_PAIRS)


def pick_next():
    """Next pair from a persisted shuffle-bag: every pair is used once before any
    repeat, and none repeats across a refill boundary. Falls back to random on any
    state error."""
    try:
        data = json.loads(_BAG_STATE.read_text())
    except Exception:
        data = {}
    bag = data.get("bag") or []
    last = data.get("last")
    bag = [i for i in bag if isinstance(i, int) and 0 <= i < len(ALL_PAIRS)]
    if not bag:
        bag = list(range(len(ALL_PAIRS)))
        random.shuffle(bag)
        if last is not None and len(bag) > 1 and bag[0] == last:
            bag[0], bag[-1] = bag[-1], bag[0]
    idx = bag.pop(0)
    try:
        _BAG_STATE.parent.mkdir(exist_ok=True)
        _BAG_STATE.write_text(json.dumps({"bag": bag, "last": idx}))
    except Exception:
        pass
    return ALL_PAIRS[idx]


if __name__ == "__main__":
    title, sub, subj = pick_next()
    print(f"{title}\n  {sub}\n  [scene: {subj}]")
    print(f"({len(ALL_PAIRS)} pairs available)")
