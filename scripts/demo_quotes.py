#!/usr/bin/env python3
"""Combinatorial demotivational generator for the Demotivator poster series.

Every poster is (TITLE, SUBTITLE, SCENE_SUBJECT):
  - TITLE      : the big all-caps word (e.g. "AMBITION").
  - SUBTITLE   : the smaller sarcastic anti-motivational line underneath.
  - SCENE_SUBJECT : the literal subject gemma should render SINCERELY and epically
    (the irony lives in the caption, never in the image).

The algorithm is a slot machine, but the humor is theme-locked: a demotivator
only lands when the subtitle subverts its own title, so setups and punchlines
are written PER TITLE and only ever combined within their theme:

    SUBTITLE = SETUP[title] + " " + PUNCHLINE[title] + "."
    SCENE    = SCENE_BASE + " " + SCENE_MOOD
    POSTER   = (TITLE, SETUP x PUNCHLINE) x SCENE

Grammar contract: every setup is a capitalized gerund phrase, every punchline is
a clause that attaches cleanly after any gerund phrase in the same theme, so all
16 setup x punchline combos per title read as intended jokes. Scene bases carry
no time-of-day/light words (the mood supplies those). The full cross-product is
enumerated in pseudo-random order by feeding a persisted counter through a
Feistel permutation of the space — no combination repeats until all have been
used.

Every 8th pick returns one of the hand-written classics in CLASSIC_PAIRS so the
original fully-curated lines stay in rotation.

Keep every scene subject wholesome and safe-for-work so the Ideogram safety
filter never trips. Edit the banks freely, but keep every theme at exactly
_SETUPS_PER x _PUNCHES_PER lines (asserted on import) so the index space stays
uniform.
"""
import json
import math
import random
from pathlib import Path

# Persisted counter so the half-hourly launchd job (a fresh process each run)
# walks the combination space without repeats.
_BAG_STATE = Path(__file__).resolve().parent.parent / "logs" / "demo_quote_bag.json"

_SETUPS_PER = 4
_PUNCHES_PER = 4

# (TITLE, [setups], [punchlines]) — any setup + any punchline within one theme
# must read as a coherent joke about that title.
THEMES = [
    ("AMBITION",
     ["Climbing tirelessly toward the corner office",
      "Sacrificing every weekend to get ahead",
      "Outworking everyone around you",
      "Chasing the next rung with everything you have"],
     ["only to find the ladder was leaning against the wrong wall",
      "so somebody above you can enjoy the view",
      "while the finish line quietly moves itself",
      "because wanting more beats asking why"]),
    ("TEAMWORK",
     ["Pulling together as one",
      "Sharing the workload equally, in theory",
      "Trusting your teammates completely",
      "Combining everyone's unique talents"],
     ["so one person can do the work of five",
      "so the credit can find the person who did the least",
      "because blame is easier to share than effort",
      "right up until someone has to stay late"]),
    ("MEETINGS",
     ["Gathering the whole team",
      "Blocking out another hour",
      "Aligning on next steps",
      "Discussing it one more time"],
     ["to decide when to meet again",
      "because an email would have taken two minutes",
      "so the decision can be postponed together",
      "until the problem outlives everyone's interest"]),
    ("SUCCESS",
     ["Reaching the summit at last",
      "Getting everything you asked for",
      "Finally arriving where you dreamed of being",
      "Standing alone at the top"],
     ["just in time to see the next, taller mountain",
      "and discovering the view includes all your new problems",
      "while everyone waits for you to do it again",
      "and finding it is base camp for someone else's expedition"]),
    ("MEDIOCRITY",
     ["Doing the bare minimum",
      "Blending seamlessly into the crowd",
      "Setting the bar comfortably low",
      "Coasting at a sustainable pace"],
     ["because excellence is exhausting and nobody checks",
      "so no one ever expects more of you",
      "while the overachievers burn out beautifully",
      "because it takes far less effort and few people notice"]),
    ("DREAMS",
     ["Following your dreams wherever they lead",
      "Believing in yourself against all odds",
      "Reaching for the stars",
      "Refusing to give up on the dream"],
     ["because the alarm clock always wins in the end",
      "even though the odds have already done the math",
      "while rent quietly comes due on the first",
      "because someone has to be the cautionary tale"]),
    ("LEADERSHIP",
     ["Confidently pointing the way forward",
      "Inspiring others to follow you",
      "Making the tough calls",
      "Setting the vision from above"],
     ["so no one notices you're lost too",
      "because someone had to stand in front",
      "while the people behind you carry the map",
      "and delegating the consequences"]),
    ("PATIENCE",
     ["Waiting calmly for your moment",
      "Trusting that good things take time",
      "Holding out for the right opportunity",
      "Letting things unfold naturally"],
     ["until the thing you wanted stops mattering",
      "while the impatient people take everything",
      "because it looks like wisdom and costs nothing",
      "until waiting quietly becomes the plan itself"]),
    ("POTENTIAL",
     ["Carrying all that promise",
      "Being capable of so much more",
      "Holding limitless possibility inside you",
      "Showing such early promise"],
     ["and keeping it safely unused",
      "which everyone will mention at every review",
      "because promise is easier to admire than results",
      "right up until it becomes a deadline"]),
    ("PERSISTENCE",
     ["Trying the same thing again",
      "Refusing to quit",
      "Pushing through every setback",
      "Getting up one more time than you fall"],
     ["with renewed enthusiasm and the same plan",
      "because stopping would require admitting things",
      "long after the universe made its position clear",
      "because the wall is bound to give up eventually"]),
    ("PLANNING",
     ["Making a beautiful, detailed plan",
      "Mapping every step in advance",
      "Preparing for every possible outcome",
      "Scheduling the work down to the minute"],
     ["as a comforting substitute for doing anything",
      "so reality has something specific to ignore",
      "because the plan can't fail if it never starts",
      "and filing it next to the other perfect plans"]),
    ("INNOVATION",
     ["Disrupting the industry",
      "Thinking boldly outside the box",
      "Reimagining everything from scratch",
      "Building the future today"],
     ["by adding steps to something that worked",
      "until it looks exactly like the old thing, but slower",
      "because the old box had already solved the problem",
      "and rebranding the problem as a roadmap"]),
    ("CONFIDENCE",
     ["Speaking with total certainty",
      "Walking in like you own the place",
      "Trusting your gut completely",
      "Projecting unshakable certainty"],
     ["right up until the first follow-up question",
      "because doubt requires paying attention",
      "since nobody checks the math on a firm handshake",
      "while being wrong at full volume"]),
    ("HOPE",
     ["Believing tomorrow will be different",
      "Keeping the faith no matter what",
      "Looking for the silver lining",
      "Expecting the best"],
     ["because it never learned to read the room",
      "while making no changes whatsoever",
      "since the evidence was never consulted",
      "because the alternative requires a plan"]),
    ("PROGRESS",
     ["Moving boldly forward",
      "Upgrading everything in sight",
      "Marching toward a brighter future",
      "Improving things continuously"],
     ["by trading problems you understood for ones you don't",
      "and calling the sideways motion growth",
      "while carefully preserving the original problem",
      "one mandatory update at a time"]),
    ("EXPERIENCE",
     ["Learning things the hard way",
      "Accumulating years of wisdom",
      "Making every mistake personally",
      "Earning your scars one lesson at a time"],
     ["so you can recognize the mistake as you make it again",
      "which the budget values slightly below a cheaper hire",
      "because the test always comes before the lesson",
      "so you can watch younger people ignore all of it"]),
    ("DEADLINES",
     ["Racing against the clock",
      "Committing to an aggressive timeline",
      "Promising it by Friday",
      "Working backward from an impossible date"],
     ["that was invented in a meeting you missed",
      "because panic is the only motivation that ever shows up",
      "while the scope quietly doubles",
      "since nothing focuses the mind like certain doom"]),
    ("COMPROMISE",
     ["Meeting exactly in the middle",
      "Finding common ground",
      "Giving a little to get a little",
      "Keeping everyone at the table happy"],
     ["so everyone can be equally disappointed",
      "where neither good idea survives",
      "because half a solution feels like teamwork",
      "until nobody remembers what either side wanted"]),
    ("DESTINY",
     ["Trusting that everything happens for a reason",
      "Following the path meant for you",
      "Letting fate take the wheel",
      "Believing it was all written in the stars"],
     ["because the accidents needed a better story",
      "since responsibility was the other option",
      "while the stars decline to comment",
      "because a plan would imply someone is steering"]),
    ("CHANGE",
     ["Embracing change with open arms",
      "Reinventing yourself once again",
      "Welcoming the new era",
      "Adapting to the latest direction"],
     ["because this reorganization will surely be the one",
      "until it asks anything of you",
      "the same way you embraced the last four",
      "since the old misery had gotten too familiar"]),
    ("FOCUS",
     ["Concentrating with all your might",
      "Blocking out every distraction",
      "Giving it your undivided attention",
      "Zeroing in on the goal"],
     ["on the one thing that didn't matter",
      "while the important things wait politely, then leave",
      "until a notification arrives",
      "and perfecting what no one asked about"]),
    ("GENIUS",
     ["Being the smartest person in the room",
      "Having the answer before the question",
      "Seeing what no one else sees",
      "Operating on another level"],
     ["in rooms selected very carefully",
      "because listening was never on the table",
      "and being absolutely insufferable about it",
      "while ordinary people ship working products"]),
    ("LOYALTY",
     ["Standing by the company through everything",
      "Giving your best years to the team",
      "Turning down every other offer",
      "Staying when everyone else left"],
     ["which will be mentioned warmly in the layoff email",
      "and trusting the company feels the same",
      "while the new hire starts at double your salary",
      "since the exit was clearly marked the whole time"]),
    ("OPTIMISM",
     ["Seeing the glass half full",
      "Assuming the best about everyone",
      "Smiling through the chaos",
      "Expecting it all to work out"],
     ["of whatever is quietly evaporating",
      "because denial, properly dressed, looks like leadership",
      "since the facts were never invited",
      "right up until it doesn't"]),
]

for _t, _s, _p in THEMES:
    assert len(_s) == _SETUPS_PER and len(_p) == _PUNCHES_PER, \
        f"{_t}: every theme needs exactly {_SETUPS_PER} setups and {_PUNCHES_PER} punchlines"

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
_DIM_SIZES = (len(THEMES), _SETUPS_PER, _PUNCHES_PER, len(SCENE_BASES), len(SCENE_MOODS))
TOTAL = math.prod(_DIM_SIZES)

# Feistel permutation over [0, TOTAL): maps the plain counter 0,1,2,... to a
# pseudo-random order of the whole space. Bijective, so nothing repeats until
# every combination has been used, and every slot (theme, setup, punchline,
# scene, mood) shuffles independently between consecutive picks.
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
    """Map a flat index in [0, TOTAL) to a (title, subtitle, scene) poster."""
    digits = []
    for size in _DIM_SIZES:
        digits.append(idx % size)
        idx //= size
    theme_i, setup_i, punch_i, base_i, mood_i = digits
    title, setups, punches = THEMES[theme_i]
    subtitle = f"{setups[setup_i]} {punches[punch_i]}."
    scene = f"{SCENE_BASES[base_i]} {SCENE_MOODS[mood_i]}"
    return title, subtitle, scene


def pick(seed: int):
    """Return (title, subtitle, scene_subject) deterministically for a seed."""
    return _decode(_scramble(seed))


def pick_random():
    return _decode(random.randrange(TOTAL))


def pick_next():
    """Next poster from the persisted counter: walks the whole combination space
    in a fixed pseudo-random order with no repeats, sprinkling in a curated
    classic every _CLASSIC_EVERY picks. Skips ahead if the drawn subtitle
    happens to equal the previous poster's (about a 1-in-384 draw, but jarring
    on back-to-back posters). Falls back to random on state errors."""
    try:
        data = json.loads(_BAG_STATE.read_text())
        n = int(data.get("n", 0))
        last_sub = data.get("last_sub")
    except Exception:
        n, last_sub = 0, None
    if n % _CLASSIC_EVERY == _CLASSIC_EVERY - 1:
        poster = ALL_PAIRS[(n // _CLASSIC_EVERY) % len(ALL_PAIRS)]
    else:
        poster = pick(n)
        while poster[1] == last_sub:
            n += 1
            poster = pick(n)
    try:
        _BAG_STATE.parent.mkdir(exist_ok=True)
        _BAG_STATE.write_text(json.dumps({"n": n + 1, "last_sub": poster[1]}))
    except Exception:
        return pick_random()
    return poster


if __name__ == "__main__":
    title, sub, subj = pick_next()
    print(f"{title}\n  {sub}\n  [scene: {subj}]")
    print(f"({TOTAL:,} generated combinations + {len(ALL_PAIRS)} classics)")
