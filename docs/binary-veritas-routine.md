# Binary Veritas hourly inspiration routine

Every hour, generates one portrait poster (832×1472): an **inspiring quote**
(Bible verse or famous quote) lettered onto an **AI-designed scene**, rendered
locally with Ideogram 4. No external API, no API key, no cost.

## How it works

The hourly driver (`scripts/binary_veritas_generate.py`) does this each run:

1. **Pick a quote** — a curated entry from `scripts/bv_quotes.py` (vetted Bible
   verses + famous quotes). The text is driver-controlled, so it is always exact.
2. **Design a scene** — the local `gemma` model writes an Ideogram 4 JSON caption
   for a fitting, varied scene (nature, people, cosmic, cities… cohesive cinematic
   look). gemma never touches the quote text.
3. **Assemble + render** — the driver inserts the exact quote as a `text` element
   in the JSON caption and renders with the Ideogram 4 dual-model pipeline.
4. **Block check + re-roll** — Ideogram 4's safety filter occasionally false-
   positives and returns a grey "Image blocked by safety filter" card. The driver
   detects it (`scripts/bv_blockcheck.py`), discards it, and re-rolls a fresh
   scene + seed — up to 4 attempts — so **only a clean image is ever kept**.
5. `SaveImage` writes the poster to `output/BinaryVeritas/`.

Because it waits for each render and may re-roll, a run can take 20–80 min.
launchd runs only one instance at a time, so a long run simply skips the next
hourly fire until it finishes.

## The ComfyUI server (auto-started)

A launchd agent — `launchd/com.binaryveritas.comfyui-server.plist`,
`com.binaryveritas.comfyui-server` — runs the ComfyUI server:
- **RunAtLoad** starts it at login (survives reboots).
- **KeepAlive** restarts it if it crashes.
- Always with `PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0`.

That env var is **required**: on this 64 GB Mac, MPS caps a single process at
~34 GiB by default; the two Ideogram 4 fp8 models + text encoders fill that, so
generation OOMs at VAE decode without it (~30 GB headroom remains, so it's safe).

```bash
# Status:        launchctl print gui/$(id -u)/com.binaryveritas.comfyui-server | grep -E "state|pid"
# Restart now:   launchctl kickstart -k gui/$(id -u)/com.binaryveritas.comfyui-server
# Stop server:   launchctl bootout gui/$(id -u)/com.binaryveritas.comfyui-server   (KeepAlive means kill alone won't keep it down)
# Re-install:    cp launchd/com.binaryveritas.comfyui-server.plist ~/Library/LaunchAgents/ && \
#                launchctl bootout  gui/$(id -u)/com.binaryveritas.comfyui-server 2>/dev/null; \
#                launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.binaryveritas.comfyui-server.plist
```

Manual start (only if the agent is not installed):
`PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0 venv/bin/python main.py`

## Pieces

- `scripts/bv_quotes.py` — curated quote library (edit to add/remove quotes).
- `workflows/binary_veritas_api.json` — the Ideogram 4 image graph; the driver
  patches in the assembled JSON caption + a random seed.
- `scripts/binary_veritas_generate.py` — driver: pick quote → gemma scene →
  render → block-check / re-roll.
- `scripts/bv_blockcheck.py` — detects Ideogram safety-refusal cards.
- `scripts/bv_build_gallery.py` — builds `gallery/index.html`; skips any block card.
- `launchd/com.binaryveritas.ideogram.plist` — hourly trigger.
- `launchd/com.binaryveritas.gallery.plist` — rebuilds the gallery on each new image.

## Outputs & logs

- Posters: `output/BinaryVeritas/BV_*.png`. The quote + scene are embedded in the
  PNG's prompt metadata (and shown in the gallery).
- Gallery: `gallery/index.html` (auto-rebuilds; never shows a block card).
- Run log: `logs/binary_veritas.log` — `OK <file> quote=…`, or `BLOCKED … re-rolling`.

## Operate

```bash
# Run now (don't wait for the hour):
launchctl kickstart -k gui/$(id -u)/com.binaryveritas.ideogram

# Status / last exit code:
launchctl print gui/$(id -u)/com.binaryveritas.ideogram | grep -E "state =|last exit"

# Change cadence: edit StartInterval (seconds) in the plist, then reinstall:
cp launchd/com.binaryveritas.ideogram.plist ~/Library/LaunchAgents/
launchctl bootout gui/$(id -u)/com.binaryveritas.ideogram
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.binaryveritas.ideogram.plist

# Stop / uninstall:
launchctl bootout gui/$(id -u)/com.binaryveritas.ideogram
rm ~/Library/LaunchAgents/com.binaryveritas.ideogram.plist
```

## Notes

- The Mac must be awake at the top of the hour for a run to fire; missed
  `StartInterval` runs are not stacked. Use a `pmset` wake schedule if needed.
- If ComfyUI is not running when a run fires, the driver logs `SKIP:` and exits
  cleanly.
- To add/remove quotes, edit `scripts/bv_quotes.py`. To change the scene style,
  edit `SCENE_INSTRUCTION` in `scripts/binary_veritas_generate.py`.
