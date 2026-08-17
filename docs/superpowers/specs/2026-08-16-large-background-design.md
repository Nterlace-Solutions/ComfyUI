# Large Background Generator — Design

**Date:** 2026-08-16
**Status:** Approved, ready for implementation planning
**Target:** a single still image larger than 7280x3600 px, generated locally on this Mac.

## Problem

No local model on this machine renders a 26-megapixel image in one pass. The
largest workable base render on MPS is a little over 1.5 MP. Producing a
7280x3600+ background therefore requires a multi-stage pipeline: render small,
enlarge, then reintroduce real detail at full size.

## Goal

A reusable command-line tool in this repo that turns an optional text prompt
into a finished background image of at least 7280x3600 px, using only local
models and the running ComfyUI server.

## Non-goals

Deliberately excluded to keep the first version small:

- No launchd scheduling. This is an on-demand tool. Turning it into an hourly
  job later is a separate task covered by the `comfyui-poster-job` skill.
- No text or logo overlay. The output is a wordless image.
- No gallery/web integration.
- No aspect-ratio preset library. Base dimensions are overridable by flag; the
  default targets the 2:1 shape the requested size implies.

## Output size

| Stage | Dimensions | Megapixels |
|---|---|---|
| Base render | 1824 x 912 | 1.66 |
| After 4x ESRGAN | 7296 x 3648 | 26.6 |
| Final (default) | 7296 x 3648 | 26.6 |
| Final (`--exact`) | 7280 x 3600 | 26.2 |

7296x3648 clears the 7280x3600 floor on both axes, so the default output needs
no crop. `--exact` centre-crops to the literal requested numbers for callers
that need them.

The base is 2.0:1 rather than the requested 2.0222:1. The difference is 0.4
percent of frame width. Matching the odd ratio exactly would force base
dimensions that are not multiples of 16, which the sampler handles poorly. The
`--exact` crop absorbs the difference.

## Architecture

Five stages. ComfyUI owns every model operation; Python owns orchestration and
pixel assembly. This split follows the existing drivers in this repo, where
`binary_veritas_generate.py` submits graphs over HTTP and `bv_text.py` /
`bv_logo.py` do PIL post-processing.

### Stage 1 — Resolve the prompt

If a prompt is supplied on the command line, use it verbatim.

Otherwise gemma designs one. This reuses the mini-graph pattern from
`scripts/binary_veritas_generate.py:158-168`: a `CLIPLoader` pointed at
`gemma4_e4b_it_fp8_scaled.safetensors` with `type: "ideogram4"`, feeding a
`TextGenerate` node, read back through `PreviewAny`. Unlike Binary Veritas,
which needs a JSON scene object, this asks for a single plain-prose sentence
describing a wordless scenic background, so no JSON parsing is involved.

If gemma fails or returns empty text, fall back to a hardcoded default prompt
and log a warning. Prompt resolution never aborts the run.

### Stage 2 — Base render

z-image turbo, following the proven settings in
`workflows/z_image/z_image_turbo_t2i_api.json`: `UNETLoader` on
`z_image_turbo_bf16.safetensors`, `CLIPLoader` on `qwen_3_4b.safetensors`,
`VAELoader` on `ae.safetensors`, `ModelSamplingAuraFlow` shift 3.0,
`EmptySD3LatentImage` at 1824x912, `KSampler` at 8 steps, cfg 1.0, euler /
simple, denoise 1.0.

### Stage 3 — 4x ESRGAN upscale

`UpscaleModelLoader` on `4x-UltraSharp.pth` feeding `ImageUpscaleWithModel`,
in the same graph as stage 2 so the base image never round-trips over HTTP.
The model is already downloaded to `models/upscale_models/` (64 MB, sha256
`a5812231fc936b42...`).

The graph has two `SaveImage` nodes — one on the base render, one on the
upscaled result — so `--keep-intermediates` needs no second submission. The
driver always retrieves the upscaled image and discards the base unless that
flag is set.

### Stage 4 — Tiled refinement

ESRGAN enlarges cleanly but invents no new detail, so a 7296px-wide result is
soft at 100 percent zoom. A low-denoise img2img pass over overlapping tiles
puts real texture back.

The driver crops each tile with PIL, uploads it via ComfyUI's
`/upload/image` endpoint, and submits a small img2img graph: `LoadImage` →
`VAEEncode` → `KSampler` (denoise 0.25, steps 16) → `VAEDecode` → `SaveImage`.

Steps are raised from 8 to 16 for this stage because denoise 0.25 against an
8-step schedule leaves only two effective sampler steps, which is too few to
add convincing detail. 16 steps at denoise 0.25 gives four.

**Tile prompt differs from the scene prompt, and this matters.** Refining a
tile with the full composition prompt is the standard failure mode of this
technique: a tile containing nothing but sky, told "misty alpine valley",
hallucinates a mountain into the sky. Tiles instead receive a fixed, generic
detail prompt containing no compositional content at all:

> `sharp focus, fine natural texture, crisp detail, high quality photograph`

This is a constant, not derived from the scene prompt. Deriving style words
from gemma's free-form prose would need fuzzy keyword extraction, which is
guesswork that can leak subject nouns back into the tile prompt — exactly the
failure this stage is avoiding. A `--tile-prompt` flag overrides the constant
for cases where the scene has a strong non-photographic medium (an oil
painting, say) that the default would fight.

### Stage 5 — Reassemble and save

Feathered blend into a float32 accumulator, then write to
`output/Backgrounds/`.

## Tile grid

Defaults: tile 1024, overlap 128, therefore stride 896.

Tile origins along an axis of length L are `i * stride` for every `i` where
`i * stride + tile <= L`. If the last such tile does not reach the end of the
axis, one final tile is added at `L - tile`, clamped to the edge.

For the default 7296x3648 image this yields:

- **Columns:** x = 0, 896, 1792, 2688, 3584, 4480, 5376, 6272. The last tile
  ends at exactly 7296, so no clamped extra column is added. **8 columns.**
- **Rows:** y = 0, 896, 1792, then a clamped final row at 3648 - 1024 = 2624.
  That last row overlaps its neighbour by 192px rather than 128px. **4 rows.**
- **32 tiles total.**

### Blending

Each tile gets a separable weight ramp. The weight rises linearly from 0 to 1
across the overlap width on any edge that has a neighbour, and stays flat at 1
on any edge that is the image border. Horizontal and vertical ramps multiply.

Output is accumulated as `sum(weight * tile) / sum(weight)` per pixel.

Normalising by the accumulated weight — rather than assuming the weights sum
to 1 — is what makes the irregular 192px overlap in the clamped last row
correct without special-casing it. Any overlap width blends properly.

## Components

| File | Responsibility |
|---|---|
| `scripts/bg_generate.py` | Driver. Resolves prompt, submits graphs, runs the tile loop, writes output. |
| `scripts/bg_prompt.py` | gemma scene-prompt generation and the hardcoded fallback prompt. |
| `scripts/bg_tiles.py` | Pure-Python tile grid and feather-blend maths. No ComfyUI or network dependency. |
| `workflows/background/bg_base_api.json` | Stages 2 and 3: z-image t2i at 1824x912 plus 4x ESRGAN. |
| `workflows/background/bg_tile_i2i_api.json` | Stage 4: single-tile img2img with a denoise parameter. |
| `tests-unit/background_test/test_bg_tiles.py` | Unit tests for `bg_tiles.py`. |

`bg_tiles.py` is deliberately separated from `bg_generate.py`. It is the only
part of the system with non-obvious logic, and isolating it as pure functions
over numpy arrays means it can be tested without a GPU, a server, or a model.

## Command-line interface

```
python scripts/bg_generate.py [PROMPT] [options]

  PROMPT                 Scene description. If omitted, gemma writes one.
  --seed N               Base render seed. Default: random, always logged.
  --denoise F            Tile refine strength. Default: 0.25
  --tile-prompt TEXT     Override the fixed tile detail prompt.
  --tile N               Tile size in px. Default: 1024
  --overlap N            Tile overlap in px. Default: 128
  --width N              Base render width. Default: 1824
  --height N             Base render height. Default: 912
  --no-refine            Skip stage 4. Fast preview.
  --exact                Centre-crop the result to exactly 7280x3600.
  --keep-intermediates   Also save the base and pre-refine upscaled images.
  --out DIR              Output directory. Default: output/Backgrounds
```

Output filename: `bg_YYYYMMDD-HHMMSS_<seed>.png`.

## Error handling

The driver exits 0 in all non-exceptional cases, matching the convention in
the other drivers in this repo so a future launchd wrapper never crash-loops.

Failures degrade rather than abort:

- gemma prompt generation fails → hardcoded fallback prompt, warning logged.
- A tile fails after its retries → that tile's un-refined ESRGAN pixels are
  used instead. The image is locally softer, never holed or half-written.
- Base render fails → this is fatal, since there is nothing to degrade to.
  Log the error and exit 0.

Logs go to `logs/background.log`, alongside the other job logs.

## Testing

**Unit** (`tests-unit/background_test/test_bg_tiles.py`, no server needed):

- The grid covers every pixel of the image, with no gaps.
- The last row/column clamp lands exactly on the image edge.
- Accumulated weights are strictly positive everywhere, so the division is
  always safe.
- Split-then-blend with an identity transform reconstructs the input image to
  within floating-point tolerance. This is the key test: it proves the blend
  maths is lossless when refinement is a no-op.
- Images smaller than one tile produce a single tile, not a negative origin.
- A non-default overlap (e.g. 192, matching the clamped row) blends correctly.

**Integration:** a `--no-refine` run produces a 7296x3648 file.

**Manual:** a full run, inspected at 100 percent zoom for tile seams.

## Risks

**Base render may exhaust memory at 1824x912.** The proven z-image config on
this machine runs at 1024x1024 (1.05 MP); 1824x912 is 1.6x that. If it fails,
fall back to a 1536x768 base, ESRGAN 4x to 6144x3072, then Lanczos to
7296x3648. Verify this early with a `--no-refine` smoke run before building
stage 4.

**Visible tile seams or semantic drift.** Mitigated by low denoise, the
generic tile prompt, and weight normalisation. If seams persist, raise the
overlap; if drift persists, lower the denoise.

**Host memory.** The full-size accumulator is 7296 x 3648 x 3 x 4 bytes = 319
MB, plus a 106 MB weight buffer. With models resident the machine currently
reports around 10 GB free, so this fits, but the driver must hold only one
full-resolution accumulator and must not keep a list of all 32 decoded tiles.

## Prerequisites

- ComfyUI server running on `http://127.0.0.1:8188`.
- `4x-UltraSharp.pth` in `models/upscale_models/`. **Done** — downloaded
  2026-08-16, 64 MB.
