# Binary Veritas Hourly Ideogram 4 Routine — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An unattended macOS `launchd` job that, every hour, asks `claude -p` for a fresh on-brand Binary Veritas prompt and generates one portrait image with the local Ideogram 4 model in ComfyUI.

**Architecture:** A minimal validated API-format ComfyUI graph (Approach B) replicates Ideogram 4's dual-model AuraFlow pipeline. A driver script patches the prompt + random seed into the graph and POSTs it to `http://127.0.0.1:8188/prompt`. A `launchd` agent fires the driver hourly, headless. If the server is down the run exits cleanly; if prompt generation fails a fallback prompt is used.

**Tech Stack:** Python 3 stdlib only (`urllib`, `json`, `random`, `subprocess`) via the repo venv at `venv/bin/python`; `claude -p` headless (`/Users/nterlace/.local/bin/claude`); macOS `launchd`.

**Spec:** `docs/superpowers/specs/2026-06-17-binary-veritas-hourly-ideogram-design.md`

**Key facts (verified against the live server, 2026-06-17):**
- Models: `ideogram4_fp8_scaled.safetensors` (conditional), `ideogram4_unconditional_fp8_scaled.safetensors` (unconditional), both `weight_dtype: default`.
- CLIP: `CLIPLoader` → `qwen3vl_8b_fp8_scaled.safetensors`, type `ideogram4`, device `default`.
- VAE: `flux2-vae.safetensors`.
- Pipeline params copied from the working Ultra workflow: `ModelSamplingAuraFlow.shift=5`, `CFGOverride{cfg:3, start_percent:0.7, end_percent:1.0}`, `DualModelGuider.cfg=5`, `BasicScheduler{scheduler:"simple", steps:28, denoise:1}`, `KSamplerSelect.sampler_name="euler"`.
- Negative conditioning = `ConditioningZeroOut` of the positive (text-free unconditional pass).
- The rgthree `Power Lora Loader` nodes in the original are no-op passthroughs (no LoRAs) and are dropped.
- Default size: portrait **832×1472** (~9:16, both divisible by 16); confirmed in Task 2.

**Conventions:**
- All paths absolute under `/Users/nterlace/Apps/ComfyUI` (= `$ROOT`).
- Run all Python with `venv/bin/python`.
- Commit after each task.

---

### Task 1: Scaffolding and ignores

**Files:**
- Create: `scripts/` (dir), `workflows/` already exists, `logs/` (dir)
- Modify: `.gitignore`

- [ ] **Step 1: Create directories**

```bash
cd /Users/nterlace/Apps/ComfyUI
mkdir -p scripts logs
```

- [ ] **Step 2: Add ignore rules**

Append to `.gitignore` (create if missing):

```gitignore
# Binary Veritas routine
/logs/
/output/BinaryVeritas/
```

- [ ] **Step 3: Verify**

Run: `cd /Users/nterlace/Apps/ComfyUI && git check-ignore logs/x.log output/BinaryVeritas/x.png`
Expected: both paths printed (meaning they are ignored).

- [ ] **Step 4: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add .gitignore
git commit -m "chore: scaffolding + ignores for Binary Veritas routine

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 2: Build and validate the API workflow template

**Files:**
- Create: `workflows/binary_veritas_api.json`

This is the minimal Ideogram 4 graph in ComfyUI **API format** (flat object keyed by string node id; each node has `class_type` + `inputs`; links are `[node_id, output_index]`). `CLIPTextEncode.text` and `RandomNoise.noise_seed` are placeholders patched at run time.

- [ ] **Step 1: Write the template**

Create `workflows/binary_veritas_api.json` with exactly:

```json
{
  "unet_cond": {
    "class_type": "UNETLoader",
    "inputs": { "unet_name": "ideogram4_fp8_scaled.safetensors", "weight_dtype": "default" }
  },
  "unet_uncond": {
    "class_type": "UNETLoader",
    "inputs": { "unet_name": "ideogram4_unconditional_fp8_scaled.safetensors", "weight_dtype": "default" }
  },
  "clip": {
    "class_type": "CLIPLoader",
    "inputs": { "clip_name": "qwen3vl_8b_fp8_scaled.safetensors", "type": "ideogram4", "device": "default" }
  },
  "vae": {
    "class_type": "VAELoader",
    "inputs": { "vae_name": "flux2-vae.safetensors" }
  },
  "modelsampling": {
    "class_type": "ModelSamplingAuraFlow",
    "inputs": { "model": ["unet_cond", 0], "shift": 5.0 }
  },
  "cfgoverride": {
    "class_type": "CFGOverride",
    "inputs": { "model": ["modelsampling", 0], "cfg": 3.0, "start_percent": 0.7, "end_percent": 1.0 }
  },
  "clip_encode": {
    "class_type": "CLIPTextEncode",
    "inputs": { "clip": ["clip", 0], "text": "%%PROMPT%%" }
  },
  "zeroout": {
    "class_type": "ConditioningZeroOut",
    "inputs": { "conditioning": ["clip_encode", 0] }
  },
  "guider": {
    "class_type": "DualModelGuider",
    "inputs": {
      "model": ["cfgoverride", 0],
      "positive": ["clip_encode", 0],
      "cfg": 5.0,
      "model_negative": ["unet_uncond", 0],
      "negative": ["zeroout", 0]
    }
  },
  "scheduler": {
    "class_type": "BasicScheduler",
    "inputs": { "model": ["modelsampling", 0], "scheduler": "simple", "steps": 28, "denoise": 1.0 }
  },
  "noise": {
    "class_type": "RandomNoise",
    "inputs": { "noise_seed": 0 }
  },
  "sampler": {
    "class_type": "KSamplerSelect",
    "inputs": { "sampler_name": "euler" }
  },
  "latent": {
    "class_type": "EmptyFlux2LatentImage",
    "inputs": { "width": 832, "height": 1472, "batch_size": 1 }
  },
  "samplercustom": {
    "class_type": "SamplerCustomAdvanced",
    "inputs": {
      "noise": ["noise", 0],
      "guider": ["guider", 0],
      "sampler": ["sampler", 0],
      "sigmas": ["scheduler", 0],
      "latent_image": ["latent", 0]
    }
  },
  "decode": {
    "class_type": "VAEDecode",
    "inputs": { "samples": ["samplercustom", 0], "vae": ["vae", 0] }
  },
  "save": {
    "class_type": "SaveImage",
    "inputs": { "images": ["decode", 0], "filename_prefix": "BinaryVeritas/BV" }
  }
}
```

- [ ] **Step 2: Validate the graph against the live server (the test)**

This substitutes a real prompt + seed and submits, then waits for the image to land. Run:

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python - <<'PY'
import json, urllib.request, random, time, copy, pathlib
g = json.load(open("workflows/binary_veritas_api.json"))
g = copy.deepcopy(g)
g["clip_encode"]["inputs"]["text"] = "a glowing blue binary data stream forming a human eye, dark cyber background, circuitry, cinematic, high contrast, Binary Veritas brand"
g["noise"]["inputs"]["noise_seed"] = random.randint(0, 2**63 - 1)
body = json.dumps({"prompt": g}).encode()
req = urllib.request.Request("http://127.0.0.1:8188/prompt", data=body, headers={"Content-Type": "application/json"})
resp = json.load(urllib.request.urlopen(req, timeout=30))
pid = resp["prompt_id"]
print("queued prompt_id:", pid)
# poll history until done
for _ in range(120):
    time.sleep(5)
    h = json.load(urllib.request.urlopen(f"http://127.0.0.1:8188/history/{pid}", timeout=30))
    if pid in h and h[pid].get("status", {}).get("completed"):
        imgs = h[pid]["outputs"].get("save", {}).get("images", [])
        print("DONE, images:", imgs)
        break
else:
    raise SystemExit("FAIL: generation did not complete in 10 min")
PY
ls -t output/BinaryVeritas/ | head -3
```

Expected: prints `queued prompt_id`, then `DONE, images: [...]`, and `ls` shows a fresh `BV_*.png`. If the graph errors (bad input name / type), the `/prompt` call returns HTTP 400 with a node-validation message — fix the offending node's inputs in the JSON and re-run. If 832×1472 is rejected by the model, adjust `latent` width/height to the nearest accepted ~9:16 multiple-of-16 size and re-run, then keep that size.

- [ ] **Step 3: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add workflows/binary_veritas_api.json
git commit -m "feat: validated minimal Ideogram 4 API workflow for Binary Veritas

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 3: Brand prompt generator

**Files:**
- Create: `scripts/bv_prompt.py`

Returns one fresh Binary Veritas image prompt via `claude -p`. On any failure (claude missing, timeout, empty output) it returns a rotating fallback so a run never produces nothing. Importable (`generate_prompt()`) and runnable standalone.

- [ ] **Step 1: Write the script**

Create `scripts/bv_prompt.py`:

```python
#!/usr/bin/env python3
"""Generate one on-brand Binary Veritas image prompt via `claude -p`."""
import subprocess
import sys

CLAUDE_BIN = "/Users/nterlace/.local/bin/claude"

BRAND_BRIEF = (
    "Binary Veritas is a tech / AI / data brand. Its visual identity: dark "
    "backgrounds, glowing data and circuitry, abstract binary and 'truth' "
    "themes, sleek futuristic composition, high contrast, cinematic lighting. "
    "Write ONE vivid image-generation prompt (a single line, no quotes, no "
    "preamble, no markdown) for a striking, recognizably on-brand Binary "
    "Veritas image. Vary the subject each time. End with: "
    "'Binary Veritas brand, vertical phone wallpaper composition'."
)

# Rotating fallbacks if claude is unavailable; varied so repeated failures differ.
FALLBACKS = [
    "a glowing blue binary data stream coalescing into a human eye, dark cyber "
    "background, fine circuitry, volumetric light, cinematic, high contrast, "
    "Binary Veritas brand, vertical phone wallpaper composition",
    "a towering monolith of cascading green code in a black void, refracted "
    "neon edges, particles of light, ultra-detailed, cinematic, Binary Veritas "
    "brand, vertical phone wallpaper composition",
    "an abstract neural network of luminous nodes over a dark grid horizon, "
    "teal and violet glow, depth of field, futuristic, Binary Veritas brand, "
    "vertical phone wallpaper composition",
    "a crystalline AI core pulsing with binary light inside a dark data center, "
    "reflective floor, cinematic rim light, high contrast, Binary Veritas brand, "
    "vertical phone wallpaper composition",
]


def _fallback(seed: int) -> str:
    return FALLBACKS[seed % len(FALLBACKS)]


def generate_prompt(fallback_seed: int = 0) -> str:
    """Return a prompt string; never raises."""
    try:
        out = subprocess.run(
            [CLAUDE_BIN, "-p", BRAND_BRIEF, "--model", "haiku"],
            capture_output=True, text=True, timeout=120,
        )
        text = (out.stdout or "").strip().strip('"').strip()
        # Guard against refusals / empty / multi-paragraph noise.
        if out.returncode == 0 and 20 <= len(text) <= 1200 and "\n\n" not in text:
            return " ".join(text.split())
    except Exception:
        pass
    return _fallback(fallback_seed)


if __name__ == "__main__":
    print(generate_prompt())
    sys.exit(0)
```

- [ ] **Step 2: Test the happy path**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/python scripts/bv_prompt.py`
Expected: a single line of prompt text mentioning Binary Veritas, no quotes, no markdown.

- [ ] **Step 3: Test the fallback**

Run (simulates claude missing by pointing the binary at a bad path):

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python - <<'PY'
import scripts.bv_prompt as m
m.CLAUDE_BIN = "/nonexistent/claude"
print(m.generate_prompt(1))
PY
```

Expected: prints fallback index 1 ("a towering monolith of cascading green code…"). No traceback.

- [ ] **Step 4: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add scripts/bv_prompt.py
git commit -m "feat: Binary Veritas brand prompt generator via claude -p

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 4: Driver script

**Files:**
- Create: `scripts/binary_veritas_generate.py`

Health-checks the server, gets a prompt, patches prompt + random seed into the template, POSTs to `/prompt`, and logs. Exits 0 in all non-exceptional cases (so launchd never crash-loops).

- [ ] **Step 1: Write the script**

Create `scripts/binary_veritas_generate.py`:

```python
#!/usr/bin/env python3
"""Hourly Binary Veritas image generation driver for ComfyUI."""
import copy
import json
import os
import random
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.bv_prompt import generate_prompt  # noqa: E402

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

    seed = random.randint(0, 2**63 - 1)
    prompt = generate_prompt(fallback_seed=seed)

    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    graph["clip_encode"]["inputs"]["text"] = prompt
    graph["noise"]["inputs"]["noise_seed"] = seed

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

    log(f"QUEUED prompt_id={resp.get('prompt_id')} seed={seed} prompt={prompt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Test with server up**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/python scripts/binary_veritas_generate.py`
Expected: prints a `QUEUED prompt_id=... seed=... prompt=...` line; the same line appended to `logs/binary_veritas.log`. Within ~1–2 min a new `output/BinaryVeritas/BV_*.png` appears (`ls -t output/BinaryVeritas/ | head -1`).

- [ ] **Step 3: Test with server "down"**

Run (points the driver at a dead port to simulate the server being down):

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python - <<'PY'
import scripts.binary_veritas_generate as d
d.SERVER = "http://127.0.0.1:0"
print("exit:", d.main())
PY
tail -1 logs/binary_veritas.log
```

Expected: prints `exit: 0` and a `SKIP: ComfyUI server not reachable` line. No traceback.

- [ ] **Step 4: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add scripts/binary_veritas_generate.py
git commit -m "feat: Binary Veritas hourly generation driver

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 5: launchd agent

**Files:**
- Create: `launchd/com.binaryveritas.ideogram.plist` (version-controlled copy)
- Install to: `~/Library/LaunchAgents/com.binaryveritas.ideogram.plist`

- [ ] **Step 1: Write the plist into the repo**

Create `launchd/com.binaryveritas.ideogram.plist` (run `mkdir -p launchd` first):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.binaryveritas.ideogram</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/nterlace/Apps/ComfyUI/venv/bin/python</string>
        <string>/Users/nterlace/Apps/ComfyUI/scripts/binary_veritas_generate.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/nterlace/Apps/ComfyUI</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/Users/nterlace/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>HOME</key>
        <string>/Users/nterlace</string>
    </dict>
    <key>StartInterval</key>
    <integer>3600</integer>
    <key>RunAtLoad</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/launchd.out.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/launchd.err.log</string>
</dict>
</plist>
```

- [ ] **Step 2: Install and load**

```bash
cd /Users/nterlace/Apps/ComfyUI
cp launchd/com.binaryveritas.ideogram.plist ~/Library/LaunchAgents/
launchctl bootout gui/$(id -u)/com.binaryveritas.ideogram 2>/dev/null || true
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.binaryveritas.ideogram.plist
launchctl print gui/$(id -u)/com.binaryveritas.ideogram | grep -E "state|program" | head
```

Expected: the agent prints with `state = running` or `waiting`, and the program path is the driver. (`RunAtLoad` fires one run immediately.)

- [ ] **Step 3: Force a run and verify**

```bash
cd /Users/nterlace/Apps/ComfyUI
launchctl kickstart -k gui/$(id -u)/com.binaryveritas.ideogram
sleep 5
tail -2 logs/binary_veritas.log
```

Expected: a fresh `QUEUED prompt_id=...` (server up) or `SKIP:` (server down) line dated now. A new image appears under `output/BinaryVeritas/` within ~2 min when the server is up.

- [ ] **Step 4: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add launchd/com.binaryveritas.ideogram.plist
git commit -m "feat: hourly launchd agent for Binary Veritas routine

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

### Task 6: Operator docs

**Files:**
- Create: `docs/binary-veritas-routine.md`

- [ ] **Step 1: Write the runbook**

Create `docs/binary-veritas-routine.md`:

```markdown
# Binary Veritas hourly image routine

Generates one on-brand Binary Veritas image every hour with the local
Ideogram 4 model in ComfyUI.

## Pieces
- `workflows/binary_veritas_api.json` — minimal Ideogram 4 API graph (template).
- `scripts/bv_prompt.py` — writes a fresh prompt via `claude -p` (fallbacks built in).
- `scripts/binary_veritas_generate.py` — driver: patch prompt + seed, POST to ComfyUI.
- `launchd/com.binaryveritas.ideogram.plist` — hourly trigger (installed to ~/Library/LaunchAgents).

## Requirements
- ComfyUI server running locally (`venv/bin/python main.py`). If it is down at the
  top of the hour, that run is skipped and logged; the next hour proceeds normally.
- The Mac must be awake. (Optional: `pmset` a wake schedule, or `caffeinate`.)

## Outputs & logs
- Images: `output/BinaryVeritas/BV_*.png`
- Run log: `logs/binary_veritas.log`
- launchd stdio: `logs/launchd.out.log`, `logs/launchd.err.log`

## Operate
- Run now:    `launchctl kickstart -k gui/$(id -u)/com.binaryveritas.ideogram`
- Status:     `launchctl print gui/$(id -u)/com.binaryveritas.ideogram | head`
- Change cadence: edit `StartInterval` (seconds) in the plist, then:
  `cp launchd/com.binaryveritas.ideogram.plist ~/Library/LaunchAgents/ && \`
  `launchctl bootout gui/$(id -u)/com.binaryveritas.ideogram && \`
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.binaryveritas.ideogram.plist`
- Stop:       `launchctl bootout gui/$(id -u)/com.binaryveritas.ideogram`
```

- [ ] **Step 2: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add docs/binary-veritas-routine.md
git commit -m "docs: Binary Veritas routine runbook

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Self-Review

**Spec coverage:**
- Local-only trigger → Task 5 launchd (StartInterval 3600). ✓
- Headless, no Claude session → driver + `claude -p`, Task 3/4. ✓
- Fresh prompt each run → Task 3 `generate_prompt`. ✓
- Minimal Ideogram 4 graph (Approach B) → Task 2, validated live. ✓
- Portrait phone size → Task 2 `EmptyFlux2LatentImage` 832×1472. ✓
- SaveImage prefix `BinaryVeritas/BV` → Task 2. ✓
- Server-down clean exit, fallback prompt, logging → Task 4 + Task 3. ✓
- Cadence one-line change → documented Task 6. ✓
- Outputs/logs ignored → Task 1. ✓

**Placeholder scan:** `%%PROMPT%%` / `noise_seed:0` in the template are intentional, patched in Task 2 validation and at runtime in Task 4. No TBD/TODO. ✓

**Type consistency:** node ids (`clip_encode`, `noise`, `save`) referenced identically in Task 2 (template), Task 4 (driver patches `graph["clip_encode"]["inputs"]["text"]`, `graph["noise"]["inputs"]["noise_seed"]`), and Task 2 validation. `generate_prompt(fallback_seed=...)` signature matches its callers. ✓
