#!/usr/bin/env python3
"""Hourly Binary Veritas driver: an inspiring quote on an AI-designed scene.

Each run: pick a curated quote (Bible verse or famous quote), have the local
gemma model design a fitting, varied scene as an Ideogram 4 JSON caption, then
assemble the final caption with the EXACT quote placed as a rendered `text`
element (so scripture is never re-worded by the model), and render with
Ideogram 4 (832x1472). The prompt source is controlled in Python, so the quote
text is always accurate; only the surrounding scene is model-invented.

Exits 0 in all non-exceptional cases so the launchd agent never crash-loops.
"""
import copy
import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.bv_quotes import pick_next  # noqa: E402
from scripts.bv_blockcheck import is_blocked  # noqa: E402
from scripts.bv_logo import stamp, stamp_website  # noqa: E402
from scripts.bv_text import render_quote  # noqa: E402
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("ideogram")

SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "binary_veritas_api.json"
IMG_DIR = ROOT / "output" / "BinaryVeritas"
LOGFILE = ROOT / "logs" / "binary_veritas.log"
GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")
MAX_ATTEMPTS = CFG.get("max_attempts", 4)  # re-roll past Ideogram's (false-positive) safety blocks

# Typography moods for the PIL quote overlay (see scripts/bv_text.py). One is
# chosen at random each successful render for hour-to-hour variety.
MOODS = CFG.get("moods", ["inspirational", "energetic", "calm", "retro"])

# Rotate the subject so gemma stops converging on "solitary ancient stone monument
# in golden-hour mist" (that template was over-represented among safety-blocked
# renders and made the posters repetitive). One is chosen at random each run.
SUBJECT_POOL = CFG.get("subject_pool", [
    "a calm ocean or coastline under shifting light",
    "a still lake or river reflecting the sky",
    "a field of wildflowers or tall grass in a breeze",
    "a forest clearing with light filtering through leaves",
    "rolling hills or meadows under a wide sky",
    "a desert with dunes and long soft shadows",
    "snow-covered pines or a quiet winter landscape",
    "autumn foliage in warm colour",
    "a dramatic sky: clouds, aurora, or a sunbeam break",
    "a starry night sky or the cosmos",
    "gentle rain or morning dew on plants",
    "a single tree of a specific kind in an open landscape",
    "a winding trail or open road into the distance",
    "a lighthouse or small boat by the sea",
    "a tranquil garden or blossoming branch",
    "still life: an open book, a candle, a compass, a key, a feather",
    "a bird or deer or other gentle animal in nature",
    "abstract flowing light, colour, or geometric forms",
    "a mountain range or valley at a fresh time of day",
    "a waterfall or misty gorge",
])

SCENE_INSTRUCTION = CFG.get("scene_instruction", (
    "You design image scenes for inspirational posters. Given a quote, invent ONE "
    "striking, original scene whose MOOD AND MEANING clearly match the quote — a "
    "viewer should feel the scene and the quote belong together (echo the quote's "
    "metaphor, emotion, or subject). Use THIS subject as a starting point and bend "
    "it to fit the quote's meaning: {subject}. Make it fresh and specific — do NOT "
    "default to a lone ancient stone monument, archway, or lantern (those are overused).\n"
    "Vary the LIGHTING too — not always dramatic rim light or chiaroscuro; freely use "
    "soft daylight, blue hour, bright overcast, clear midday, or colourful skies. Keep a "
    "cohesive premium look with rich depth and tasteful colour, and leave calm, uncluttered "
    "negative space in the UPPER portion of the frame (a quote is overlaid there later).\n\n"
    "CRITICAL — the scene must contain NO text, words, letters, numbers, signage, captions, "
    "labels, logos, or typography of any kind. It is a pure wordless image.\n\n"
    "IMPORTANT — follow these rules so the image is never refused by the model's safety "
    "filter:\n"
    "- Use people SPARINGLY. Most scenes should be pure landscape or nature with no "
    "figure at all. Include a person ONLY when it genuinely fits the quote's meaning — "
    "and then keep them rare, tiny, distant, and silhouetted within a larger landscape, "
    "never a close-up (a large or arbitrary figure creates a literal story that clashes "
    "with the quote). No faces, portraits, or photorealistic human anatomy, and no words "
    "like brain, eye, body, flesh, skin, bare, tight, chest.\n"
    "- No violent or destructive metaphors. Avoid explode, shatter, smash, burst, pierce, "
    "slash, bleed, blood, die, wound, strike, crack, broken, sever — use calm synonyms "
    "(e.g. 'broken glass' -> 'glass pattern'; 'light piercing' -> 'light shining through').\n"
    "- Never name a real person, public figure, celebrity, company, brand, or trademark.\n"
    "- Use plain, simple, concrete vocabulary and keep every field short; over-elaborate "
    "prompts confuse the filter. Keep everything gentle, wholesome, and safe-for-work.\n\n"
    "Output ONLY one minified JSON object - no markdown, no code fences, no commentary - "
    "with exactly these keys:\n"
    '{{"high_level_description": "<one sentence describing the scene>", '
    '"style_description": {{"aesthetics": "<short>", "lighting": "<short>", '
    '"medium": "<short>", "art_style": "<short>"}}, '
    '"compositional_deconstruction": {{"background": "<short>", "elements": []}}}}\n\n'
    'The quote this scene should suit: "{quote}"  -  {source}'
))

FALLBACK_SCENE = {
    "high_level_description": "A serene mountain horizon at golden hour with soft drifting clouds.",
    "style_description": {
        "aesthetics": "calm, uplifting",
        "lighting": "warm golden-hour light",
        "medium": "photographic",
        "art_style": "cinematic realism",
    },
    "compositional_deconstruction": {
        "background": "layered mountains under a glowing sky with wide open negative space",
        "elements": [],
    },
}


def log(msg: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(line)
    LOGFILE.parent.mkdir(exist_ok=True)
    with open(LOGFILE, "a") as f:
        f.write(line + "\n")


def server_up() -> bool:
    try:
        urllib.request.urlopen(f"{SERVER}/", timeout=5)
        return True
    except Exception:
        return False


def submit(graph: dict) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(
        f"{SERVER}/prompt", data=body, headers={"Content-Type": "application/json"}
    )
    return json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]


def poll(pid: str, tries: int, interval: int):
    for _ in range(tries):
        time.sleep(interval)
        h = json.load(urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=30))
        if pid in h:
            st = h[pid]["status"]
            if st.get("completed"):
                return h[pid]["outputs"]
            if st.get("status_str") == "error":
                return None
    return None


def gen_scene(quote: str, source: str, seed: int, subject: str):
    """Ask gemma for a JSON scene that suits the quote. Returns dict or None."""
    instr = SCENE_INSTRUCTION.format(quote=quote, source=source, subject=subject)
    g = {
        "clip": {"class_type": "CLIPLoader",
                 "inputs": {"clip_name": GEMMA, "type": "ideogram4", "device": "default"}},
        "gen": {"class_type": "TextGenerate", "inputs": {
            "clip": ["clip", 0], "prompt": instr, "max_length": 512,
            "sampling_mode": "on", "sampling_mode.temperature": 1.0,
            "sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95,
            "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.05,
            "sampling_mode.seed": seed, "thinking": False, "use_default_template": True}},
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }
    try:
        pid = submit(g)
    except Exception as e:
        log(f"WARN: scene-gen submit failed ({e}); using fallback scene")
        return None
    outs = poll(pid, tries=96, interval=5)  # up to ~8 min (waits out a busy queue)
    if not outs:
        return None
    txt = (outs.get("out", {}).get("text") or [""])[0]
    try:
        scene = json.loads(txt)
        if isinstance(scene, dict) and "compositional_deconstruction" in scene:
            return scene
    except Exception:
        pass
    return None


def build_caption(scene: dict) -> dict:
    """Return a textless caption. The quote/author are composited later with PIL
    (see scripts/bv_text.py), so the Ideogram scene must carry no text at all."""
    cap = copy.deepcopy(scene)
    comp = cap.setdefault("compositional_deconstruction", {})
    comp.setdefault("background", "")
    comp["elements"] = []
    return cap


# width/height/steps live in the workflow template, not here, so a config
# override patches the graph the same way the caption and seed already do.
RENDER_NODES = {
    "width": ("latent", "width"),
    "height": ("latent", "height"),
    "steps": ("scheduler", "steps"),
}


def apply_render_config(graph: dict, cfg: dict) -> dict:
    """Patch template render settings from config. Missing nodes are skipped."""
    for key, (node, field) in RENDER_NODES.items():
        if key in cfg and node in graph:
            graph[node].setdefault("inputs", {})[field] = cfg[key]
    return graph


def render_once(quote, source):
    """Generate one image (scene + quote). Return (filename, blocked_bool) or None."""
    scene = gen_scene(quote, source, random.randint(0, 2**31 - 1), random.choice(SUBJECT_POOL))
    if scene is None:
        scene = copy.deepcopy(FALLBACK_SCENE)
    caption = build_caption(scene)
    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    apply_render_config(graph, CFG)
    graph["clip_encode"]["inputs"]["text"] = json.dumps(caption, ensure_ascii=False)
    graph["noise"]["inputs"]["noise_seed"] = random.randint(0, 2**63 - 1)
    try:
        pid = submit(graph)
    except urllib.error.HTTPError as e:
        log(f"ERROR: /prompt HTTP {e.code}: {e.read().decode()[:300]}")
        return None
    except Exception as e:
        log(f"ERROR: /prompt failed: {e}")
        return None
    outs = poll(pid, tries=300, interval=10)  # up to ~50 min (render + any queue)
    if not outs:
        log(f"ERROR: render {pid} did not complete")
        return None
    imgs = outs.get("save", {}).get("images", [])
    if not imgs:
        return None
    fn = imgs[0]["filename"]
    return fn, is_blocked(IMG_DIR / fn)


def main() -> int:
    if not server_up():
        log("SKIP: ComfyUI server not reachable at 127.0.0.1:8188")
        return 0

    quote, source = pick_next()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        result = render_once(quote, source)
        if result is None:
            return 0  # error already logged; try again next hour
        fn, blocked = result
        if not blocked:
            path = IMG_DIR / fn
            mood = random.choice(MOODS)
            render_quote(path, quote, source, mood=mood)  # quote center-top + author below
            stamp(path)          # logo bottom-left, semi-transparent
            stamp_website(path)  # "Elgrandeartisto.com" bottom-center
            log(f"OK {fn} quote={quote!r} source={source!r} mood={mood}"
                + (f" (after {attempt} attempts)" if attempt > 1 else ""))
            return 0
        # Ideogram safety-refusal card: discard and re-roll.
        try:
            (IMG_DIR / fn).unlink()
        except OSError:
            pass
        log(f"BLOCKED {fn} (attempt {attempt}/{MAX_ATTEMPTS}) — discarded, re-rolling")

    log(f"GAVE UP after {MAX_ATTEMPTS} blocked attempts quote={quote!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
