# Binary Veritas — Hourly Ideogram 4 Image Routine

**Date:** 2026-06-17
**Status:** Approved design (Approach B)

## Goal

An unattended local routine that, every hour, generates one fresh on-brand
image for the brand **Binary Veritas** using the locally-installed Ideogram 4
model in ComfyUI. Each run uses a newly-written prompt (so images vary in
subject, not just seed) and saves a portrait image sized for a phone screen.

## Constraints

- ComfyUI runs locally at `http://127.0.0.1:8188` on this Mac (MPS). A cloud
  scheduled agent cannot reach it, so the routine MUST run locally.
- Generation must be triggered headless — no open Claude Code session required.
- Must not crash-loop or wedge if ComfyUI is not running at trigger time.

## Brand: Binary Veritas

Tech / AI / data aesthetic. Visual cues: dark backgrounds, glowing data and
circuitry, abstract binary / truth themes, sleek futuristic composition,
high contrast, cinematic lighting. The prompt generator's system prompt
encodes this so every image is recognizably on-brand while varying in subject.

## Approach (B): minimal Ideogram 4 txt2img graph

Rather than flatten the 66-node Ultra workflow (subgraphs, dual SaveImage,
area-prompting, rgthree group nodes) into API format each run, we build one
clean, validated API-format graph that replicates Ideogram 4's core sampling
path. Area prompting is intentionally dropped — it needs hand-authored regions
per image and is not automatable.

### Core pipeline (extracted from the Ultra workflow's generation subgraph)

```
UNETLoader(ideogram4_fp8_scaled)              ─┐
UNETLoader(ideogram4_unconditional_fp8_scaled)─┤→ DualModelGuider ─┐
CLIPLoader(gemma4_e4b_it_fp8_scaled)                               │
   → CLIPTextEncode(positive prompt) ─────────────────────────────┤
   → ConditioningZeroOut (negative) ───────────────────────────────┤
ModelSamplingAuraFlow(shift=5) ────────────────────────────────────┤
CFGOverride ───────────────────────────────────────────────────────┘
RandomNoise(seed) ─┐
KSamplerSelect ────┤
BasicScheduler(simple, 28 steps, denoise=1) ─┤→ SamplerCustomAdvanced
EmptyFlux2LatentImage(W×H) ───────────────────┘   → VAEDecode(flux2-vae)
   → SaveImage(prefix "BinaryVeritas/BV_")
```

Exact widget values (AuraFlow shift, step count, CFGOverride params, scheduler)
are copied from the working Ultra workflow and **confirmed by test-queueing the
template against the live server before the template is considered done.**

### Image size

Portrait for a phone screen, ~9:16. Default **832×1472** (both divisible by 16).
Locked during template validation if Ideogram 4 prefers different dimensions.

## Components

1. **`workflows/binary_veritas_api.json`** — validated minimal API-format graph
   (template). Placeholders for prompt text and seed are patched per run.

2. **`scripts/bv_prompt.py`** — calls `claude -p` headless with the Binary
   Veritas brand system prompt; returns one image-prompt string. Reuses existing
   Claude Code auth (no API key to manage). Uses a small/fast model for cost.
   On failure, falls back to a built-in rotating seed prompt so a run never
   produces nothing.

3. **`scripts/binary_veritas_generate.py`** — the driver:
   - health-check `GET /` on the ComfyUI server; if down, log and exit 0.
   - get prompt from `bv_prompt.py`.
   - load template, inject prompt into the CLIPTextEncode node and a fresh
     random seed into RandomNoise.
   - `POST /prompt` with the graph; log the returned `prompt_id`.
   - append a line to `logs/binary_veritas.log`.

4. **`~/Library/LaunchAgents/com.binaryveritas.ideogram.plist`** — launchd agent,
   `StartInterval 3600`, runs the driver via the venv Python, redirects stdout/
   stderr to `logs/`. Cadence changed by editing one integer + reload.

## Data flow per run

launchd (hourly) → driver → [server up?] → bv_prompt (claude -p) → patch template
→ POST /prompt → ComfyUI generates → SaveImage writes
`ComfyUI/output/BinaryVeritas/BV_*.png` → driver logs prompt_id + prompt.

## Output

`ComfyUI/output/BinaryVeritas/BV_YYYYMMDD-*.png`, one per hour. Seed randomized
every run so images always differ.

## Failure handling

- Server down → log + clean exit (launchd retries next hour; no crash loop).
- Prompt generation fails → fallback prompt used; run still produces an image.
- Bad `/prompt` response → logged with status; next hour unaffected.

## Out of scope

- Area prompting / region control (not automatable).
- Cloud scheduling (server is local-only).
- Auto-posting images to social platforms (generation only).

## Token note

~24 `claude -p` calls/day, indefinitely, each a tiny prompt-writing task on a
small model. Cadence is one line in the plist if throttling is wanted later.
