# Binary Veritas hourly image routine

Generates one on-brand **Binary Veritas** image every hour with the local
Ideogram 4 model in ComfyUI. The prompt for each image is written fresh, on the
fly, by the local **gemma** model (no external API, no API key, no cost), then
rendered by Ideogram 4 at portrait phone resolution (832×1472).

## How it works

One self-contained ComfyUI graph does everything:

1. `CLIPLoader(gemma4_e4b_it)` → `TextGenerate` writes a fresh, seed-varied
   Binary Veritas prompt (tech / AI / data aesthetic) from a baked-in brief.
2. That prompt flows straight into `CLIPTextEncode` and the Ideogram 4
   dual-model AuraFlow pipeline.
3. `SaveImage` writes the result to `output/BinaryVeritas/`.

The hourly driver just randomizes two seeds (the gemma prompt seed and the
diffusion noise seed) and queues the graph. It does **not** wait for the render.

## ⚠️ Required: launch the ComfyUI server with the MPS memory cap lifted

On this 64 GB Mac, macOS/MPS caps a single process at ~34 GiB by default. The
two Ideogram 4 fp8 models + text encoders fill that, so generation OOMs unless
the cap is lifted. **Always start the ComfyUI server like this:**

```bash
cd /Users/nterlace/Apps/ComfyUI
PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0 venv/bin/python main.py
```

With ~34 GB of models and 64 GB physical, ~30 GB of headroom remains, so lifting
the cap is safe here. If you start ComfyUI without this variable, the hourly job
will queue jobs that fail at the VAE-decode step and no image will be produced.

## Performance

Each image takes roughly **20 minutes** on this Mac (the dual-model guider runs
both fp8 models every step, 28 steps). That fits comfortably inside the hourly
cadence. If the server is busy/slow and a run is still going when the next hour
fires, jobs simply queue and run in order.

## Pieces

- `workflows/binary_veritas_api.json` — the self-contained API graph (template).
- `scripts/binary_veritas_generate.py` — driver: patch seeds, POST to ComfyUI.
- `launchd/com.binaryveritas.ideogram.plist` — hourly trigger (installed to
  `~/Library/LaunchAgents/`).

## Outputs & logs

- Images: `output/BinaryVeritas/BV_*.png`
- The exact gemma-written prompt for each image is embedded in that PNG's
  metadata (ComfyUI saves the workflow into the PNG) and is also visible in the
  ComfyUI history. The driver log records the seeds + queue id, not the text.
- Run log: `logs/binary_veritas.log`
- launchd stdio: `logs/launchd.out.log`, `logs/launchd.err.log`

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

- The Mac must be awake at the top of the hour for a run to fire. If it is
  asleep, that run is missed (launchd does not stack missed `StartInterval`
  runs). Use a `pmset` wake schedule if you want guaranteed hourly runs.
- If ComfyUI is not running when a run fires, the driver logs `SKIP:` and exits
  cleanly; the next hour proceeds normally.
- To change the brand look, edit the `textgen` node's `prompt` brief in
  `workflows/binary_veritas_api.json`.
