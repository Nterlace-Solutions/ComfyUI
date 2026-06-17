#!/usr/bin/env python3
"""Hourly Binary Veritas image generation driver for ComfyUI.

Loads the self-contained workflow template (gemma writes the prompt in-graph,
Ideogram 4 renders it), randomizes the prompt seed and the noise seed, and
queues one generation. Fire-and-forget: it does not wait for the ~20 min render.
The generated prompt is embedded in the saved PNG's metadata and in ComfyUI's
history, so it is always recoverable.

Exits 0 in all non-exceptional cases so the launchd agent never crash-loops.
"""
import copy
import json
import random
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "binary_veritas_api.json"
LOGFILE = ROOT / "logs" / "binary_veritas.log"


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


def main() -> int:
    if not server_up():
        log("SKIP: ComfyUI server not reachable at 127.0.0.1:8188")
        return 0

    text_seed = random.randint(0, 2**31 - 1)
    noise_seed = random.randint(0, 2**63 - 1)

    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    graph["textgen"]["inputs"]["sampling_mode.seed"] = text_seed
    graph["noise"]["inputs"]["noise_seed"] = noise_seed

    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(
        f"{SERVER}/prompt", data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        resp = json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        log(f"ERROR: /prompt HTTP {e.code}: {e.read().decode()[:300]}")
        return 0
    except Exception as e:
        log(f"ERROR: /prompt failed: {e}")
        return 0

    log(f"QUEUED prompt_id={resp.get('prompt_id')} text_seed={text_seed} noise_seed={noise_seed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
