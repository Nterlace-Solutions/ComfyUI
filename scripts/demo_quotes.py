#!/usr/bin/env python3
"""Combinatorial demotivational generator for the Demotivator poster series.

Every poster is (TITLE, SUBTITLE, SCENE_SUBJECT):
  - TITLE      : the big all-caps word (e.g. "ELITISM").
  - SUBTITLE   : the smaller sarcastic anti-motivational line underneath.
  - SCENE_SUBJECT : the literal subject gemma should render SINCERELY and epically
    (the irony lives in the caption, never in the image).

The algorithm is a slot machine:

    SUBTITLE = OPENER + ACT + TWIST + "."
    SCENE    = SCENE_BASE + " " + SCENE_MOOD
    POSTER   = TITLE x SUBTITLE x SCENE

Every bank is written so ANY combination parses: openers all end in "of"/"for"
(so a gerund follows), acts are all gerund phrases, twists all attach cleanly
after a gerund phrase, scene bases carry no time-of-day/light words (the mood
supplies those). The full cross-product is enumerated in pseudo-random order by
feeding a persisted counter through a Feistel permutation of the space — no
combination repeats until all of them have been used.

Every 8th pick returns one of the hand-written classics in CLASSIC_PAIRS so the
original fully-curated lines stay in rotation.

Keep every scene subject wholesome and safe-for-work so the Ideogram safety
filter never trips. Edit the banks freely — sizes are recomputed on import.
"""
import json
import math
import random
from pathlib import Path

# Persisted counter so the half-hourly launchd job (a fresh process each run)
# walks the combination space without repeats.
_BAG_STATE = Path(__file__).resolve().parent.parent / "logs" / "demo_quote_bag.json"

TITLES = [
    "ELITISM", "AMBITION", "MEDIOCRITY", "POTENTIAL", "PERSISTENCE",
    "TEAMWORK", "DREAMS", "LEADERSHIP", "PATIENCE", "SUCCESS",
    "OPPORTUNITY", "WISDOM", "MOTIVATION", "INDIVIDUALITY", "PROGRESS",
    "CONFIDENCE", "DEDICATION", "VISION", "HOPE", "EXCELLENCE",
    "BALANCE", "GROWTH", "FOCUS", "TRADITION", "INNOVATION",
    "LEGACY", "COMMITMENT", "PLANNING", "CURIOSITY", "GRATITUDE",
    "DISCIPLINE", "ACHIEVEMENT", "PASSION", "RESILIENCE", "SIMPLICITY",
    "DESTINY", "SYNERGY", "STRATEGY", "EFFORT", "LOYALTY",
    "HUMILITY", "OPTIMISM", "INSPIRATION", "ADAPTABILITY", "INTEGRITY",
    "EFFICIENCY", "COURAGE", "CONSISTENCY",
]

# Each opener must end so that a gerund phrase can follow ("...of", "...for").
OPENERS = [
    "The art of",
    "The proud tradition of",
    "The lifelong discipline of",
    "The delicate science of",
    "The time-honored ritual of",
    "The quiet dignity of",
    "The bold strategy of",
    "The team-building exercise of",
    "The career-defining habit of",
    "The ancient practice of",
    "The management-approved technique of",
    "Your remarkable gift for",
]

# Gerund phrases. Any of these must read after any opener.
ACTS = [
    "setting ambitious goals",
    "making detailed plans",
    "chasing recognition",
    "polishing the résumé",
    "waiting for the perfect moment",
    "rehearsing the acceptance speech",
    "reorganizing the to-do list",
    "scheduling the follow-up meeting",
    "raising the bar",
    "reinventing the wheel",
    "aiming for the stars",
    "seeking honest feedback",
    "following your passion",
    "trusting the process",
    "networking with strangers",
    "circling back later",
    "leveraging synergies",
    "thinking outside the box",
    "giving 110 percent",
    "embracing change",
    "managing expectations",
    "celebrating small wins",
    "finding your true calling",
    "keeping all options open",
]

# Clauses that attach cleanly after any gerund phrase above.
TWISTS = [
    "that no one asked for",
    "that fools absolutely no one",
    "that history will quietly delete",
    "nobody will ever thank you for",
    "everyone will take credit for later",
    "while the deadline sails past",
    "while everyone else goes home",
    "long after anyone remembers why",
    "right up until it matters",
    "until the feeling passes",
    "until it stops mattering",
    "with renewed enthusiasm",
    "with impressive consistency",
    "for reasons you've since forgotten",
    "instead of the thing itself",
    "so the panic feels organized",
    "and calling it strategy",
    "and calling it growth",
    "and expecting different results",
    "because stopping now would be embarrassing",
    "because someone has to",
    "as the budget quietly evaporates",
    "in front of people who stopped listening",
    "on a schedule no one consulted you about",
]

# Neutral scene bases: no time-of-day, light, or weather words — the mood adds those.
SCENE_BASES = [
    "a lone eagle soaring high above an endless sea of clouds",
    "a distant climber on a vast mountain ridge",
    "a wide field of identical golden wheat",
    "a quiet open plain stretching to the horizon",
    "a river carving slowly through a deep stone canyon",
    "a long line of ants crossing a broad leaf",
    "a hot-air balloon drifting alone over misty valleys",
    "a single tree standing alone on a wide grassy hill",
    "a still lake mirroring the sky",
    "a mountain summit cairn above a carpet of clouds",
    "an open wooden door on a quiet path into a forest",
    "an ancient owl perched on a bare branch",
    "a long empty road stretching toward distant mountains",
    "one red autumn leaf resting among a bed of green ones",
    "a winding trail switching back up a hillside",
    "a small sailboat alone on a wide calm ocean",
    "a lighthouse standing steady against a rolling sea",
    "a wide desert of rippled dunes",
    "a single wildflower growing from a crack in bare stone",
    "a snow-capped peak rising above the treeline",
    "a smooth stone resting at the edge of a still pond",
    "a young sapling reaching upward in a wide clearing",
    "a hawk hovering steady against an open sky",
    "an old stone bridge arching over a quiet river",
    "a field of tall grass bending in a slow wind",
    "a silent mountain range beneath a vast sky",
    "a lone pine clinging to a windswept coastal cliff",
    "a winding road seen from high above rolling green hills",
    "a fox pausing at the edge of a wide meadow",
    "a single set of footprints crossing untouched snow",
]

SCENE_MOODS = [
    "at dawn",
    "at dusk",
    "under a pale morning sky",
    "under heavy grey clouds",
    "in soft golden light",
    "in low drifting fog",
    "beneath a vast starry sky",
    "after a passing rain",
    "under a cold winter sun",
    "in the last light of day",
    "as mist rolls through",
    "under towering white clouds",
]

# Hand-written classics: (title, subtitle, scene_subject). Every 8th poster
# comes from here so the fully-curated lines stay in rotation.
CLASSIC_PAIRS = [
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
# [title, subtitle, scene_subject] triples here to grow the classics. Absent = fine.
_BANK_FILE = Path(__file__).resolve().parent / "demo_quote_bank.json"


def _load_classics():
    combined = list(CLASSIC_PAIRS)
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


ALL_PAIRS = _load_classics()  # classics pool (curated + optional bank)

# Mixed-radix dimensions of the generated space, and its size.
_DIMS = (TITLES, OPENERS, ACTS, TWISTS, SCENE_BASES, SCENE_MOODS)
TOTAL = math.prod(len(d) for d in _DIMS)

# Feistel permutation over [0, TOTAL): maps the plain counter 0,1,2,... to a
# pseudo-random order of the whole space. Bijective, so nothing repeats until
# every combination has been used, and every slot (title, opener, ..., mood)
# shuffles independently between consecutive picks.
_EBITS = ((TOTAL - 1).bit_length() + 1) // 2 * 2  # even bit-width covering TOTAL
_H = _EBITS // 2
_HMASK = (1 << _H) - 1
_KEYS = (0x3243F6A8, 0x9E3779B9, 0x85EBCA6B, 0xC2B2AE35)


def _scramble(i: int) -> int:
    """Bijection on [0, TOTAL): balanced Feistel over 2^_EBITS, cycle-walked
    back into range (expected ~2 rounds of walking)."""
    x = i % TOTAL
    while True:
        left, right = x >> _H, x & _HMASK
        for key in _KEYS:
            left, right = right, left ^ ((((right ^ key) * 0x45D9F3B) >> 5) & _HMASK)
        x = (left << _H) | right
        if x < TOTAL:
            return x


_CLASSIC_EVERY = 8  # every Nth pick is a hand-written classic


def _decode(idx: int):
    """Map a flat index in [0, TOTAL) to one choice from every bank."""
    parts = []
    for dim in _DIMS:
        parts.append(dim[idx % len(dim)])
        idx //= len(dim)
    title, opener, act, twist, base, mood = parts
    subtitle = f"{opener} {act} {twist}."
    scene = f"{base} {mood}"
    return title, subtitle, scene


def pick(seed: int):
    """Return (title, subtitle, scene_subject) deterministically for a seed."""
    return _decode(_scramble(seed))


def pick_random():
    return _decode(random.randrange(TOTAL))


def pick_next():
    """Next poster from the persisted counter: walks the whole combination space
    in a fixed pseudo-random order with no repeats, sprinkling in a curated
    classic every _CLASSIC_EVERY picks. Falls back to random on state errors."""
    try:
        data = json.loads(_BAG_STATE.read_text())
        n = int(data.get("n", 0))
    except Exception:
        n = 0
    try:
        _BAG_STATE.parent.mkdir(exist_ok=True)
        _BAG_STATE.write_text(json.dumps({"n": n + 1}))
    except Exception:
        return pick_random()
    if n % _CLASSIC_EVERY == _CLASSIC_EVERY - 1:
        return ALL_PAIRS[(n // _CLASSIC_EVERY) % len(ALL_PAIRS)]
    return pick(n)


if __name__ == "__main__":
    title, sub, subj = pick_next()
    print(f"{title}\n  {sub}\n  [scene: {subj}]")
    print(f"({TOTAL:,} generated combinations + {len(ALL_PAIRS)} classics)")
