#!/usr/bin/env python3
"""Half-hourly Demotivator driver: a sincere epic scene under a cynical caption.

Each run: pick a curated (TITLE, subtitle, scene_subject) pair, have the local
gemma model design a SINCERE, grand scene depicting that subject as an Ideogram 4
JSON caption, render it wordless with Ideogram 4 (832x1472), then composite the
exact TITLE + subtitle on top with PIL. The comedy is the contrast: the image is
earnest, the caption undercuts it. Text is controlled in Python so it is never
re-worded by the model; only the surrounding scene is model-invented.

Sibling of scripts/binary_veritas_generate.py — same machinery, inverted tone.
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
from scripts.demo_quotes import pick_next  # noqa: E402
from scripts.bv_blockcheck import is_blocked  # noqa: E402  (same Ideogram safety card)
from scripts.bv_textcheck import has_any_text  # noqa: E402  (wordless-scene contract)
from scripts.bv_logo import stamp, stamp_website  # noqa: E402  (same branding)
from scripts.demo_text import MOODS as _DEFAULT_MOODS, render_demotivator  # noqa: E402
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("demotivator")

SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "demotivator_api.json"
IMG_DIR = ROOT / "output" / "Demotivator"
LOGFILE = ROOT / "logs" / "demotivator.log"
GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")
MAX_ATTEMPTS = CFG.get("max_attempts", 4)  # re-roll past Ideogram's (false-positive) safety blocks

MOODS = CFG.get("moods", _DEFAULT_MOODS)

SCENE_INSTRUCTION = CFG.get("scene_instruction", (
    "You design image scenes for grand, sincere motivational posters. Given a single "
    "subject, invent ONE striking, original, EARNEST scene that depicts it with real "
    "grandeur, beauty, and gravitas — as if for a genuine inspirational poster. Do NOT "
    "make the scene ironic, silly, sad, or jokey; render it beautifully and sincerely. "
    "Use THIS subject as the anchor and make it fresh and specific: {subject}.\n"
    "Vary the LIGHTING — soft daylight, blue hour, bright overcast, clear midday, golden "
    "hour, or colourful skies. Keep a cohesive premium look with rich depth and tasteful "
    "colour, and leave calm, uncluttered negative space in the UPPER portion of the frame "
    "(a title is overlaid there later).\n\n"
    "CRITICAL — the scene must contain NO text, words, letters, numbers, signage, captions, "
    "labels, logos, or typography of any kind. It is a pure wordless image.\n\n"
    "IMPORTANT — follow these rules so the image is never refused by the model's safety "
    "filter:\n"
    "- Use people SPARINGLY. Most scenes should be pure landscape or nature with no figure "
    "at all. Include a person ONLY when the subject genuinely requires one — and then keep "
    "them rare, tiny, distant, and silhouetted within a larger landscape, never a close-up. "
    "No faces, portraits, or photorealistic human anatomy, and no words like brain, eye, "
    "body, flesh, skin, bare, tight, chest.\n"
    "- No violent or destructive metaphors. Avoid explode, shatter, smash, burst, pierce, "
    "slash, bleed, blood, die, wound, strike, crack, broken, sever — use calm synonyms.\n"
    "- Never name a real person, public figure, celebrity, company, brand, or trademark.\n"
    "- Use plain, simple, concrete vocabulary and keep every field short; over-elaborate "
    "prompts confuse the filter. Keep everything gentle, wholesome, and safe-for-work.\n\n"
    "Output ONLY one minified JSON object - no markdown, no code fences, no commentary - "
    "with exactly these keys:\n"
    '{{"high_level_description": "<one sentence describing the scene>", '
    '"style_description": {{"aesthetics": "<short>", "lighting": "<short>", '
    '"medium": "<short>", "art_style": "<short>"}}, '
    '"compositional_deconstruction": {{"background": "<short>", "elements": []}}}}\n\n'
    'The subject this scene should depict: "{subject}"'
))

FALLBACK_SCENE = {
    "high_level_description": "A serene mountain horizon at golden hour with soft drifting clouds.",
    "style_description": {
        "aesthetics": "grand, cinematic",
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


def gen_scene(subject: str, seed: int):
    """Ask gemma for a JSON scene depicting the subject. Returns dict or None."""
    instr = SCENE_INSTRUCTION.format(subject=subject)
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
    """Return a textless caption. The title/subtitle are composited later with PIL
    (see scripts/demo_text.py), so the Ideogram scene must carry no text at all."""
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


def render_once(subject):
    """Generate one wordless image for the subject.

    Return (filename, reason) or None. reason is None when the render is good,
    "blocked" for an Ideogram refusal card, "text" when the scene carries
    typography it was told not to render.
    """
    scene = gen_scene(subject, random.randint(0, 2**31 - 1))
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
    raw = IMG_DIR / fn
    if is_blocked(raw):
        return fn, "blocked"
    if has_any_text(raw):
        return fn, "text"
    return fn, None


def main() -> int:
    if not server_up():
        log("SKIP: ComfyUI server not reachable at 127.0.0.1:8188")
        return 0

    title, subtitle, subject = pick_next()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        result = render_once(subject)
        if result is None:
            return 0  # error already logged; try again next fire
        fn, reason = result
        if reason is None:
            path = IMG_DIR / fn
            mood = random.choice(MOODS)
            render_demotivator(path, title, subtitle, mood=mood)  # title + subtitle overlay
            stamp(path)          # logo bottom-left, semi-transparent
            stamp_website(path)  # "Elgrandeartisto.com" bottom-centre
            log(f"OK {fn} title={title!r} mood={mood}"
                + (f" (after {attempt} attempts)" if attempt > 1 else ""))
            return 0
        # Refusal card, or a scene that broke the wordless contract: discard
        # and re-roll. Keep the two verbs distinct so the log stays diagnosable.
        try:
            (IMG_DIR / fn).unlink()
        except OSError:
            pass
        verb = "BLOCKED" if reason == "blocked" else "TEXT"
        detail = ("discarded, re-rolling" if reason == "blocked"
                  else "foreign text, discarded, re-rolling")
        log(f"{verb} {fn} (attempt {attempt}/{MAX_ATTEMPTS}) — {detail}")

    log(f"GAVE UP after {MAX_ATTEMPTS} rejected attempts title={title!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
