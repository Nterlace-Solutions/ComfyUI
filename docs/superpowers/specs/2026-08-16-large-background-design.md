# Multi-Monitor Background Generator — Design

**Date:** 2026-08-16
**Revised:** 2026-08-17 — geometry corrected to the real desktop span, scheduling
moved into scope, progressive upscaling and regional editing added, all timing
and quality numbers replaced with values measured on this machine.
**Status:** Approved, ready for implementation planning

## Problem

No local model on this machine renders a 22-megapixel image in one pass. The
largest workable base render on MPS is around 1.7 MP. Producing a wallpaper
that spans six monitors therefore requires a multi-stage pipeline: render
small, enlarge, then reintroduce real detail at full size.

## Target

The display wall is **six 2560x1440 monitors, three wide by two tall**, so the
desktop span is **7680x2880** — aspect 8:3 exactly.

The tool targets that resolution precisely rather than overshooting. An exact
match means each monitor displays a native 2560x1440 slice with no rescaling,
which is the sharpest possible result. An oversized image would only be
cropped or scaled by the OS.

This supersedes the original brief of "over 7280x3600", which was an estimate.
The real span is wider and 720 px shorter.

Bezels are ignored. The image is treated as one flat canvas.

## Non-goals

- No text or logo overlay. The output is a wordless image.
- No gallery or web integration.
- No bezel compensation. Considered and declined.
- No aspect-ratio preset library. Base dimensions are flag-overridable.

## Measured facts

Every number below was probed on this hardware rather than assumed. They are
recorded here because they drive the design and would otherwise look arbitrary.

| Measurement | Value |
|---|---|
| Base render, 1824x912, 8 steps | 191 s (19.01 s/it), no OOM, 11.4 GB free at floor |
| Tile refine, 1024x1024 | ~11 s/it, **independent of denoise** |
| Denoise 0.25 vs 0.35 | 0.25 clearly better; 0.35 rewrote buildings and roads |
| 8 vs 16 steps at denoise 0.25 | Output differs by MAD 0.57/255 (0.22%) — visually indistinguishable |
| Invention, bright flat region | 1.02 levels, 5.8% of the tile's tonal range — negligible |
| Invention, dark near-empty region | 3.22 levels, **68.6%** — invents legible objects |
| Black lift in near-black areas | +4.53 levels mean |
| Colour drift per refine pass | −5.27% saturation; per-channel means shift 0.4–1.2 levels |
| Drift vs local detail correlation | −0.03 to −0.16 — content-independent |
| Determinism at fixed seed | Bit-identical output across separate submissions |

Two consequences worth stating explicitly, because they are counter-intuitive:

**KSampler runs the full `steps` count regardless of denoise.** Denoise
truncates the sigma schedule; it does not reduce iterations. Per-tile cost is
therefore linear in `steps` and completely independent of denoise.

**Step count does not affect hallucination — denoise does.** The same invented
artifacts appear identically at 8, 12 and 16 steps. Lowering steps to halve
runtime costs nothing in invention terms.

## Architecture

Five stages. ComfyUI owns every model operation; Python owns orchestration and
pixel assembly. This split follows the existing drivers in this repo, where
`binary_veritas_generate.py` submits graphs over HTTP and `bv_text.py` /
`bv_logo.py` do PIL post-processing.

### Stage 1 — Resolve the prompt

Use `--prompt` if supplied. Otherwise gemma writes one, reusing the mini-graph
pattern from `scripts/binary_veritas_generate.py:158-168`: a `CLIPLoader` on
`gemma4_e4b_it_fp8_scaled.safetensors` with `type: "ideogram4"` feeding a
`TextGenerate` node, read back through `PreviewAny`. Plain prose is requested,
not JSON, so no parsing is involved.

Gemma picks from a subject pool of roughly 15 entries. A pool is necessary
because gemma converges hard on a single template when left free — Binary
Veritas needed the same treatment. Entries centre on the requested subjects
(space battles, large futuristic cities, farm-and-plantation landscapes) plus
adjacent territory: orbital stations, ruined megastructures, night coastal
cities, canyon systems. All entries favour wide, deep-perspective scenes with
distributed interest, which suit an 8:3 canvas.

On gemma failure, fall back to a hardcoded prompt and log a warning. Prompt
resolution never aborts the run.

### Stage 2 — Base render

z-image turbo at **1920x720** — exactly 8:3, both axes multiples of 16, 1.38
MP. Settings follow the proven graph in
`workflows/z_image/z_image_turbo_t2i_api.json`: `ModelSamplingAuraFlow` shift
3.0, `EmptySD3LatentImage`, `KSampler` at 8 steps, cfg 1.0, euler / simple,
denoise 1.0.

1920x720 upscales by exactly 4x to the 7680x2880 target, and is smaller than
the 1.66 MP base already proven to run without OOM.

### Stage 3 — ESRGAN 4x

`UpscaleModelLoader` on `4x-UltraSharp.pth` feeding `ImageUpscaleWithModel`,
in the same graph as stage 2 so the base never round-trips over HTTP. The
model is present in `models/upscale_models/` (64 MB, sha256
`a5812231fc936b42...`).

The graph carries two `SaveImage` nodes — one on the base, one on the upscaled
result — so `--keep-intermediates` needs no second submission.

### Stage 4 — Progressive refinement

ESRGAN enlarges cleanly but invents no new structure. A single 4x jump means
all structure originates in the 1.38 MP base: a futuristic city gets *bigger*
buildings, never *more* buildings. Refining at an intermediate scale first
adds structure that the second upscale then carries forward.

**Pass A — 3840x1440.** Downscale the stage-3 output by half (Lanczos), refine
**10 tiles**, then Lanczos 2x back to 7680x2880.

**Pass B — 7680x2880.** Refine **36 tiles**.

The mid-scale image is produced by downscaling the 4x ESRGAN result rather
than running ESRGAN a second time. A second 4x pass on a 3840x1440 image would
produce a 14592x7296 intermediate — 106 MP, 1.3 GB as float32 — for no benefit,
since the refine pass supplies the detail anyway.

Each tile: crop with PIL, upload via `POST /upload/image`, then `LoadImage` →
`VAEEncode` → `KSampler` → `VAEDecode` → `SaveImage`.

Refine settings: **8 steps**, denoise 0.25 (luma-gated, below), cfg 1.0, euler
/ simple, shift 3.0, and a **single fixed seed shared by every tile** — probed
to be bit-deterministic, which maximises tile-to-tile consistency.

Every tile is refined. Detail-based tile skipping was considered and rejected:
uniform treatment keeps colour drift uniform across the frame, whereas skipping
would leave refined and unrefined regions with a visible ~5% saturation
mismatch at their boundary.

**Tile prompt is a fixed constant** containing no compositional content:

> `sharp focus, fine natural texture, crisp detail, high quality`

Refining a tile with the full scene prompt is the standard failure mode of this
technique — a tile containing only sky, told "space battle", hallucinates a
warship. Deriving style words from gemma's free-form prose would need fuzzy
keyword extraction that can leak subject nouns back in, which is the same
failure by a slower route. `--tile-prompt` overrides the constant when the
scene has a strong non-photographic medium.

#### Luma-gated denoise

Invention scales sharply with darkness. A bright flat region gains 1.02 levels
of unstructured grain; a dark near-empty region gains 3.22 levels of *legible
invented objects* — boulders with defined edges, shrub clumps — amounting to
68.6% of that tile's entire tonal range. Space battles are largely near-black
void, so this is the dominant quality risk.

Denoise is therefore scaled by tile mean luma `L` (0–255):

```
L >= 60          ->  denoise 0.25
L <= 20          ->  denoise 0.10
20 < L < 60      ->  linear interpolation
```

Thresholds derive from the probe: the negligible-invention tile measured
L=153, the problem tile L=11.7. Both bounds are tunable constants.

This costs no time, since per-tile cost is independent of denoise.

#### Per-tile drift correction

Each refine pass desaturates by ~5.27% and lifts blacks. Across two passes
that compounds to roughly 10%, which reads as washed-out on a wallpaper.

After refinement and before blending, each tile is corrected against **its own
input tile** by per-channel mean and standard deviation matching:

```
out' = (out - mean(out)) * (std(in) / std(out)) + mean(in)
```

clamped to [0, 255], with a guard for near-zero `std(out)`.

Correcting per tile rather than globally per pass is what prevents tile-to-tile
banding, and it also undoes the +4.53 level black lift locally, which matters
most in exactly the dark tiles where invention is worst.

This was verified end to end during probing: the transform restores all six
channel moments exactly and recovers **105%** of the saturation loss (−5.27% →
+0.26%). That it fixes saturation at all is slightly surprising, since
saturation is a cross-channel per-pixel ratio rather than a per-channel moment;
it works because the drift is a near-pure affine contraction.

Residual of roughly 1.0–1.2 levels per 128px block remains after correction.
That residual is genuine local content change from the model redrawing things,
not colour error, and no global transform removes it.

### Stage 5 — Save

JPEG quality 95 by default, sRGB, 8-bit. `--png` for lossless. A 22 MP JPEG at
q95 runs roughly 8–15 MB against 50–90 MB for PNG, and is visually identical as
a wallpaper.

Nightly output goes to `output/Backgrounds/nightly/`, on-demand to
`output/Backgrounds/manual/`. Filenames are
`bg_YYYYMMDD-HHMMSS_<seed>.jpg`.

## Tile grid

Tile size 1024, nominal overlap 128.

Origins are distributed **evenly** across each axis rather than stepped at a
fixed stride with a clamped final tile:

```python
def tile_origins(length, tile, overlap):
    if length <= tile:
        return [0]
    n = ceil((length - tile) / (tile - overlap)) + 1
    step = (length - tile) / (n - 1)
    return [round(i * step) for i in range(n)]
```

Even distribution matters here. A fixed-stride rule with a clamped last tile
produces a **degenerate tile** at these dimensions — on the 3840-wide mid pass
the clamped tile would land 128 px from its neighbour, costing a full 91 s to
re-render almost the same pixels. Even distribution also yields uniform overlap
per axis and needs no special case for any dimension.

Resulting grids:

| Pass | Size | Cols | Rows | Tiles | Col step / overlap | Row step / overlap |
|---|---|---|---|---|---|---|
| A | 3840x1440 | 5 | 2 | **10** | 704 / 320 | 416 / 608 |
| B | 7680x2880 | 9 | 4 | **36** | 832 / 192 | ~619 / ~405 |

**46 tiles total.**

### Blending

Each tile carries a separable weight ramp. Weight rises linearly from 0 to 1
across the overlap width on any edge with a neighbour, and stays flat at 1 on
any edge that is the image border. Horizontal and vertical ramps multiply.

The ramp width is the **actual** overlap for that axis (`tile - step`), not the
nominal 128. Even distribution makes actual overlap meet or exceed nominal, so
using it gives a wider, smoother transition for free.

Output accumulates as `sum(weight * tile) / sum(weight)`. Normalising by
accumulated weight — rather than assuming weights sum to 1 — makes every
overlap width correct without special-casing, including the very heavy 608 px
row overlap in pass A.

## Regional editing

After a render, any region can be re-generated without redoing the whole
pipeline.

**Addressing.** The tool writes a contact sheet alongside each image: a
downscaled JPEG with the 9x4 pass-B grid drawn on it, columns labelled A–I and
rows 1–4. Regions are named by cell (`--region C2`) or by rectangular span
(`--region C2-D3`), which resolves to the bounding box of the named cells. Raw
`--region x,y,w,h` is the underlying primitive. Cell addressing exists because
pixel coordinates cannot be eyeballed on a 7680 px canvas.

**Mechanism.** A naive approach — tile the region and refine each tile at high
denoise — fails, because high denoise drifts each tile independently and the
result is incoherent across tile boundaries. Probing confirmed this: even
denoise 0.35 rewrote buildings inconsistently.

So the edit runs coherently at low resolution, then restores detail:

1. Crop the region with a 25% context margin so the model sees surrounding
   style.
2. Downscale so the long side is at most 1024.
3. **Single** img2img pass at the edit denoise (default 0.6, `--edit-denoise`)
   with the user's edit prompt. One tile, so it is internally coherent.
4. Upscale back to region size.
5. Tiled refine at denoise 0.25 to restore fine detail, reusing stage 4.
6. Feather-blend the region back into the parent image, discarding the context
   margin.

Steps 2 and 4 are skipped when the region is already 1024 or smaller.

## Components

| File | Responsibility |
|---|---|
| `scripts/bg_generate.py` | Driver. Prompt, graph submission, tile loop, regional edit mode, output. |
| `scripts/bg_prompt.py` | Subject pool, gemma prompt generation, hardcoded fallback. |
| `scripts/bg_tiles.py` | Tile grid, feather blend, drift correction, luma gating. Pure numpy, no network. |
| `scripts/bg_contact.py` | Labelled contact sheet. |
| `workflows/background/bg_base_api.json` | Stages 2–3: t2i at 1920x720 plus ESRGAN 4x. |
| `workflows/background/bg_tile_i2i_api.json` | Single-tile img2img with denoise and seed parameters. |
| `launchd/com.binaryveritas.background.plist` | 9pm nightly job. |
| `tests-unit/background_test/test_bg_tiles.py` | Unit tests for `bg_tiles.py`. |

Modified:

- `launchd/com.binaryveritas.demotivator.plist` — pause window (below).
- `scripts/jobctl.sh` — register the new job in `JOBS` and `logs_for()`.

`bg_tiles.py` is deliberately separate. It holds all the non-obvious maths —
grid, blending, drift correction, luma gating — and as pure functions over
numpy arrays it tests without a GPU, a server, or a model.

## Command-line interface

```
python scripts/bg_generate.py [PROMPT] [options]

  PROMPT                 Scene description. If omitted, gemma writes one.
  --seed N               Base seed. Default: random, always logged.
  --steps N              Refine steps. Default: 8
  --denoise F            Refine denoise before luma gating. Default: 0.25
  --tile N               Tile size. Default: 1024
  --overlap N            Nominal overlap. Default: 128
  --width N              Base width. Default: 1920
  --height N             Base height. Default: 720
  --tile-prompt TEXT     Override the fixed tile detail prompt.
  --no-refine            Skip stage 4. Fast preview.
  --single-pass          Skip pass A. 4x jump only.
  --png                  Lossless output instead of JPEG q95.
  --keep-intermediates   Also save base and pre-refine images.
  --out DIR              Output directory.

  --edit FILE            Regional edit mode on an existing image.
  --region SPEC          Cell (C2), span (C2-D3), or x,y,w,h.
  --edit-prompt TEXT     What the region should become.
  --edit-denoise F       Default: 0.6
```

## Scheduling

**Nightly at 9pm** via `launchd/com.binaryveritas.background.plist`, plus
on-demand invocation.

**Queue discipline.** The driver waits for an empty ComfyUI queue before
starting. This was observed to matter, not merely predicted: during probing the
demotivator job fired mid-run and blocked the queue for 19m26s, inflating a 92 s
job to 872 s and evicting z-image from RAM.

**Demotivator pause.** Waiting at start does not prevent mid-run collisions, so
the demotivator is paused across the run window. Its
`StartCalendarInterval` changes from `{Minute: 30}` to an array of
`{Hour: h, Minute: 30}` for h in 1..19, pausing it from 20:00 to 01:30.

Declarative hours are used rather than scripted `bootout`/`bootstrap` around
each run: there is no restore step that can fail and leave the job down.

Binary Veritas needs no change — it is daily at 02:00, and a 9pm run finishing
by ~10:15pm never reaches it.

**Retention.** Keep the 30 most recent files in `output/Backgrounds/nightly/`
and delete older ones. `output/Backgrounds/manual/` is never auto-pruned, so
cleanup can never remove something deliberately made.

## Runtime

Two different numbers matter here, and conflating them is misleading.

**Compute time** — what the job costs when the GPU is its own:

| Stage | Measured |
|---|---|
| Base render + ESRGAN | 2m 45s |
| Pass A, 10 tiles @ 8 steps | 15m 53s (95.3 s/tile) |
| Pass B, 36 tiles @ 8 steps | ~57 min (95 s/tile) |
| Upload, blend, save | ~2 min |
| **Total** | **~1h 18m** |

**Wall-clock time** — what it actually takes on this shared server. A full run
measured **~2h** once queue contention is counted: a 22-minute wait for an
in-progress demotivator job before starting, plus a collision each hour the run
spans. The 8pm–1am pause window removes the collisions for the 9pm nightly job
but not for on-demand runs at other hours.

So a 9pm start finishes around 10:20pm undisturbed, and the pause window is
what keeps it there. On-demand runs should expect closer to 2 hours.

At 16 steps compute would roughly double, for output that is visually
indistinguishable from the 8-step result — confirmed by direct comparison at
100% zoom, not only by the probe's report.

A note on measuring this, because a plausible-looking metric misleads here: RMS
image gradient is **not** a valid proxy for whether refinement helped. The pass
simultaneously adds structured detail and cleans noise, and those cancel in the
aggregate — 8 steps measures 1.003x against its input while looking obviously
sharper side by side. Judge this stage visually.

## Error handling

The driver exits 0 in all non-exceptional cases, matching the other drivers in
this repo so the launchd agent never crash-loops.

Failures degrade rather than abort:

- gemma fails → hardcoded fallback prompt, warning logged.
- A tile fails after retries → that tile's pre-refine pixels are used, with
  drift correction still applied so it matches its neighbours. Locally softer,
  never holed.
- Base render fails → fatal, since there is nothing to degrade to. Log and
  exit 0.

Logs go to `logs/background.log`.

## Testing

**Unit** (`tests-unit/background_test/test_bg_tiles.py`, no server needed):

- `tile_origins` covers every pixel with no gaps, on both pass geometries.
- No degenerate tiles: every pair of adjacent origins differs by more than the
  overlap.
- The final origin plus tile size lands exactly on the axis length.
- Accumulated blend weights are strictly positive everywhere, so the division
  is always safe.
- Split-then-blend with an identity transform reconstructs the input to within
  floating-point tolerance. This is the key test — it proves the blend maths is
  lossless when refinement is a no-op.
- Images smaller than one tile produce a single tile at origin 0.
- Heavy overlap (608 px, as in pass A rows) blends correctly.
- Drift correction restores channel mean and std to the reference, and handles
  a constant-colour tile without dividing by zero.
- Luma gating returns 0.25 at L=153, 0.10 at L=11.7, and interpolates
  monotonically between the thresholds.

**Integration:** a `--no-refine` run produces a 7680x2880 file.

**Manual:** a full run inspected at 100% zoom for tile seams, and a regional
edit checked for a visible boundary.

## Risks

**Invention in dark regions is mitigated, not eliminated.** Luma gating cuts
denoise to 0.10 in near-black tiles, but does not zero it. Space battles remain
the hardest case. If artifacts persist, lower the dark-end bound further.

**Pass A row overlap is 608 px on a 1024 tile** — nearly 60%. Correct, since
blending normalises by accumulated weight, but wasteful: those rows are largely
recomputed. Acceptable at 10 tiles. If pass A ever grows, revisit tile size for
that pass specifically.

**Host memory.** The full-size float32 accumulator is 7680 x 2880 x 3 x 4 =
265 MB plus an 88 MB weight buffer. The probe saw 11.4 GB free at its floor, so
this fits — but the driver must hold one accumulator and must not retain all 36
decoded tiles.

**Base render at a new aspect is unproven.** 1920x720 is 1.38 MP against the
1.66 MP proven at 1824x912, so it is smaller and should be safer, but the
aspect ratio itself has not been rendered. Verify with a `--no-refine` smoke
run before building stage 4.

## Prerequisites

- ComfyUI server on `http://127.0.0.1:8188`.
- `4x-UltraSharp.pth` in `models/upscale_models/`. **Done** — 2026-08-16, 64 MB.
