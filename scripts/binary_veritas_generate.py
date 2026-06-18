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
from scripts.bv_quotes import pick_random  # noqa: E402

SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "binary_veritas_api.json"
LOGFILE = ROOT / "logs" / "binary_veritas.log"
GEMMA = "gemma4_e4b_it_fp8_scaled.safetensors"

SCENE_INSTRUCTION = (
    "You design image scenes for inspirational posters. Given a quote, invent ONE "
    "striking, original scene whose mood and subject suit the quote. Vary the subject "
    "widely from run to run: nature, landscapes, seascapes, mountains, forests, people, "
    "animals, cities, cosmic, gardens, still life, architecture, weather, or the abstract. "
    "Keep a cohesive premium look: cinematic lighting, rich depth, tasteful color, high "
    "quality. Leave clear, calm negative space where large text can sit legibly.\n\n"
    "Output ONLY one minified JSON object - no markdown, no code fences, no commentary - "
    "with exactly these keys:\n"
    '{{"high_level_description": "<one sentence describing the scene>", '
    '"style_description": {{"aesthetics": "<short>", "lighting": "<short>", '
    '"medium": "<short>", "art_style": "<short>"}}, '
    '"compositional_deconstruction": {{"background": "<short>", "elements": []}}}}\n\n'
    'The quote this scene should suit: "{quote}"  -  {source}'
)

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


def gen_scene(quote: str, source: str, seed: int):
    """Ask gemma for a JSON scene that suits the quote. Returns dict or None."""
    instr = SCENE_INSTRUCTION.format(quote=quote, source=source)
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


def build_caption(scene: dict, quote: str, source: str) -> dict:
    cap = copy.deepcopy(scene)
    comp = cap.setdefault("compositional_deconstruction", {})
    comp.setdefault("background", "")
    comp["elements"] = [{
        "type": "text",
        "text": f"{quote}  —  {source}",
        "desc": ("large elegant inspirational typography, crisp and perfectly legible, "
                 "correctly spelled, high contrast against the scene, centered in the "
                 "calm negative space"),
    }]
    return cap


def main() -> int:
    if not server_up():
        log("SKIP: ComfyUI server not reachable at 127.0.0.1:8188")
        return 0

    quote, source = pick_random()
    scene = gen_scene(quote, source, random.randint(0, 2**31 - 1))
    used_fallback = scene is None
    if used_fallback:
        scene = copy.deepcopy(FALLBACK_SCENE)

    caption = build_caption(scene, quote, source)
    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    graph["clip_encode"]["inputs"]["text"] = json.dumps(caption, ensure_ascii=False)
    noise = random.randint(0, 2**63 - 1)
    graph["noise"]["inputs"]["noise_seed"] = noise

    try:
        pid = submit(graph)
    except urllib.error.HTTPError as e:
        log(f"ERROR: /prompt HTTP {e.code}: {e.read().decode()[:300]}")
        return 0
    except Exception as e:
        log(f"ERROR: /prompt failed: {e}")
        return 0

    tag = " [scene=FALLBACK]" if used_fallback else ""
    log(f"QUEUED prompt_id={pid} noise={noise} quote={quote!r} source={source!r}{tag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
