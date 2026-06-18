# Binary Veritas — handoff for next conversation

_Last updated: 2026-06-17. Branch: `binary-veritas-routine` (not merged to master)._

## What this is
An hourly **local** routine on this Mac (ComfyUI + Ideogram 4, MPS) that makes one
portrait poster (832×1472): an **inspiring quote** (curated Bible verse or famous
quote) lettered onto an **AI-designed scene**, saved to `output/BinaryVeritas/` and
shown in a live `gallery/index.html`.

## Current running state
- **Hourly driver agent**: `~/Library/LaunchAgents/com.binaryveritas.ideogram.plist`
  → LOADED (reloaded at end of session; `RunAtLoad` fires one run on load).
- **Gallery watcher agent**: `com.binaryveritas.gallery` (WatchPaths on the output
  dir) → LOADED; rebuilds `gallery/index.html` on every new image.
- **ComfyUI server** (pid was 24322) running on MPS. ⚠️ **MUST be launched with**
  `PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0 venv/bin/python main.py` — without it every
  render OOMs at VAE decode (the two fp8 models + encoder exceed the default 34 GiB
  MPS cap; 64 GB box has ~30 GiB headroom so lifting it is safe). Does NOT auto-start
  on reboot.
- Gallery currently shows 10 clean images; none blocked on disk.

## Pipeline (per run)
1. `scripts/bv_quotes.py` — pick a curated quote (exact text, driver-controlled).
2. `scripts/binary_veritas_generate.py` — gemma writes an Ideogram 4 JSON caption for
   a fitting varied scene → driver inserts the EXACT quote as a `text` element →
   renders via `workflows/binary_veritas_api.json` (dual-model AuraFlow).
3. **Block check + re-roll**: `scripts/bv_blockcheck.py` detects Ideogram's grey
   "blocked by safety filter" card (grey-signature + tesseract OCR). The driver waits
   for each render, discards a blocked one, and re-rolls a fresh scene+seed up to 4
   attempts → only a clean image is kept. Runs can take 20–80 min; launchd runs one
   instance so long runs skip the next hourly fire.
4. `scripts/bv_build_gallery.py` — rebuilds the infographic gallery; also skips any
   block card (defense in depth). Reads the quote from each PNG's embedded caption.

## The safety-block problem (KEY CONTEXT)
Ideogram 4's "Image blocked by safety filter" grey card is **emergent in the model
weights** — no ComfyUI safety code, no node/param toggle, and BOTH model files share
the filter (confirmed via model card + reading `comfy/ldm/ideogram4/model.py` and
`comfy/text_encoders/ideogram4.py`). Mitigations tried, in order:
- **JSON-structured prompts** (vs plain text): reduced false positives but did NOT
  eliminate. (Kept — it's also how rendered text is specified.)
- **Auto-re-roll** (discard + regenerate): GUARANTEES clean saved output. This is the
  real fix and is live. ✅
- **Negative-prompt steering** (point CFG negative at the block card): TESTED 2026-06-17,
  **1/4 still blocked** vs ~40% baseline — marginal / within noise, NOT a reliable fix.

## ⚠️ OPEN DECISION for next session
`workflows/binary_veritas_api.json` has an **uncommitted change**: a `neg_encode`
CLIPTextEncode node steering the guider's negative at the block card (replaced the
old `ConditioningZeroOut`). The 4-render test showed it barely helped (1/4 blocked).
**Decide: keep it (commit) or revert it (`git checkout workflows/binary_veritas_api.json`).**
Either way the re-roll guarantees clean output. Recommendation: lean toward reverting
to the simpler `ConditioningZeroOut` unless a larger test shows real benefit, OR keep
it (harmless) and just commit. Nothing else is uncommitted.

## Environment gotchas (also in memory)
- Headless `claude -p` returns **401** here (OAuth via managed base URL; no refresh in
  subprocess) — that's why prompt-gen uses the local gemma model, not Claude.
- The "Image blocked by safety filter" text Claude shows on screenshots of images is a
  separate, Claude-side vision-pipeline overlay — unrelated to the in-pixel grey card.

## Good next steps / ideas
- Resolve the OPEN DECISION above and commit.
- Optional efficiency: low-step "probe" render before the full 28-step render to catch
  blocks in ~5 min instead of ~20 (cuts wasted re-roll compute).
- Optional: add a server launchd agent so ComfyUI auto-starts with the MPS env var.
- Consider merging branch `binary-veritas-routine` to master when satisfied.

## Files
- `scripts/bv_quotes.py`, `scripts/binary_veritas_generate.py`, `scripts/bv_blockcheck.py`,
  `scripts/bv_build_gallery.py`
- `workflows/binary_veritas_api.json`
- `launchd/com.binaryveritas.ideogram.plist`, `launchd/com.binaryveritas.gallery.plist`
- `docs/binary-veritas-routine.md` (runbook), `docs/superpowers/specs|plans/...` (design)
- Logs: `logs/binary_veritas.log` (`OK <file> quote=…` / `BLOCKED … re-rolling`)
