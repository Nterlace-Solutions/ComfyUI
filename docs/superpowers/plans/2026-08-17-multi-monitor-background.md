# Multi-Monitor Background Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A command-line tool that renders a 7680x2880 wallpaper for a six-monitor wall using only local models, plus a 9pm nightly job and the ability to re-generate any region of a finished image.

**Architecture:** ComfyUI owns every model operation over its HTTP API; Python owns orchestration and pixel assembly. z-image turbo renders a 1920x720 base, ESRGAN upscales it 4x, then two progressive passes of low-denoise tiled img2img restore real detail — 10 tiles at 3840x1440, then 36 at 7680x2880. All non-obvious maths (tile geometry, feathered blending, colour-drift correction, luma gating) lives in one pure-numpy module that tests without a GPU or a server.

**Tech Stack:** Python 3.14 (`venv/bin/python`), numpy 2.4.4, PIL 12.2.0, urllib (no `requests` — the repo's existing drivers use urllib), pytest, ComfyUI HTTP API, launchd.

**Spec:** [docs/superpowers/specs/2026-08-16-large-background-design.md](../specs/2026-08-16-large-background-design.md)

## Global Constraints

Every task's requirements implicitly include this section. Values are copied verbatim from the spec.

- **Target resolution:** 7680x2880 exactly. No crop, no overshoot.
- **Base render:** 1920x720 (8:3, both axes multiples of 16), 8 steps, cfg 1.0, euler / simple, `ModelSamplingAuraFlow` shift 3.0, denoise 1.0.
- **Refine:** 8 steps, denoise 0.25 before luma gating, cfg 1.0, euler / simple, shift 3.0.
- **Seed:** one fixed seed shared by every tile in a run. Sampling is bit-deterministic at fixed seed (probed).
- **Tiles:** size 1024, nominal overlap 128, origins evenly distributed. Never a fixed stride with a clamped final tile.
- **Drift correction:** per-tile per-channel mean and std matched against *that tile's own input*, never globally per pass.
- **Luma gating:** denoise 0.25 at mean luma >= 60, 0.10 at <= 20, linear between.
- **Tile prompt:** the fixed constant `sharp focus, fine natural texture, crisp detail, high quality`. Never the scene prompt.
- **Output:** JPEG quality 95 default, sRGB, 8-bit. `--png` for lossless.
- **Exit code:** 0 in all non-exceptional cases, matching the repo's other drivers so launchd never crash-loops.
- **Models (already present):** `z_image_turbo_bf16.safetensors`, `qwen_3_4b.safetensors`, `ae.safetensors`, `4x-UltraSharp.pth`, `gemma4_e4b_it_fp8_scaled.safetensors`.
- **Server:** `http://127.0.0.1:8188`.
- **Tests:** `tests-unit/scripts_test/`, named `*_test.py`, run from the repo root so `pytest.ini`'s `pythonpath = .` makes `scripts` importable. Command: `venv/bin/pytest tests-unit/scripts_test/<file> -v`.
- **Lint:** `ruff check .` must pass. CI runs it on every push.

## File Structure

| File | Responsibility |
|---|---|
| `scripts/bg_tiles.py` | **Create.** Pure numpy: tile geometry, feather weights, accumulator, drift correction, luma gating. No network, no PIL, no ComfyUI. |
| `scripts/bg_comfy.py` | **Create.** ComfyUI HTTP client: submit, poll, upload, fetch, wait-for-idle. |
| `scripts/bg_prompt.py` | **Create.** Subject pool, gemma prompt generation, hardcoded fallback. |
| `scripts/bg_contact.py` | **Create.** Labelled contact sheet. |
| `scripts/bg_generate.py` | **Create.** CLI, orchestration, tile loop, progressive passes, regional edit, output. |
| `workflows/background/bg_base_api.json` | **Create.** Base render at 1920x720 plus ESRGAN 4x, two SaveImage nodes. |
| `workflows/background/bg_tile_i2i_api.json` | **Create.** Single-tile img2img, parameterised denoise and seed. |
| `launchd/com.binaryveritas.background.plist` | **Create.** 9pm nightly. |
| `launchd/com.binaryveritas.demotivator.plist` | **Modify.** Pause window 8pm–1am. |
| `launchd/newsyslog-jobs.conf` | **Modify.** Rotation for `logs/background.log`. |
| `scripts/jobctl.sh` | **Modify.** Register the new job. |
| `tests-unit/scripts_test/bg_tiles_test.py` | **Create.** Unit tests for `bg_tiles.py`. |

`bg_tiles.py` is deliberately isolated: it holds everything with non-trivial maths, and as pure functions over numpy arrays it needs no GPU, server, or model to test. `bg_comfy.py` is split from the driver because both generation and regional editing consume it, and it is the natural seam to fake.

---

### Task 1: Base render workflow, and prove the 8:3 aspect renders

The spec's Risks section calls the 1920x720 aspect **unproven** — 1.38 MP is smaller than the 1.66 MP already probed at 1824x912, so it should be safer, but the shape itself has never been rendered. This task exists to fail fast if it doesn't. Nothing else gets built until 7680x2880 comes out the other end.

**Files:**
- Create: `workflows/background/bg_base_api.json`

**Interfaces:**
- Consumes: nothing.
- Produces: a graph template with two substitution tokens, `%%PROMPT%%` (string) and `%%SEED%%` (integer, written as a JSON number by the driver). Node ids `latent` (width/height), `sampler` (seed/steps), `save_base`, `save_up`.

- [ ] **Step 1: Create the workflow JSON**

```json
{
  "unet": {
    "class_type": "UNETLoader",
    "inputs": {"unet_name": "z_image_turbo_bf16.safetensors", "weight_dtype": "default"}
  },
  "clip": {
    "class_type": "CLIPLoader",
    "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "stable_diffusion", "device": "default"}
  },
  "vae": {
    "class_type": "VAELoader",
    "inputs": {"vae_name": "ae.safetensors"}
  },
  "modelsampling": {
    "class_type": "ModelSamplingAuraFlow",
    "inputs": {"model": ["unet", 0], "shift": 3.0}
  },
  "clip_encode": {
    "class_type": "CLIPTextEncode",
    "inputs": {"clip": ["clip", 0], "text": "%%PROMPT%%"}
  },
  "neg_encode": {
    "class_type": "CLIPTextEncode",
    "inputs": {"clip": ["clip", 0], "text": ""}
  },
  "latent": {
    "class_type": "EmptySD3LatentImage",
    "inputs": {"width": 1920, "height": 720, "batch_size": 1}
  },
  "sampler": {
    "class_type": "KSampler",
    "inputs": {
      "model": ["modelsampling", 0],
      "seed": 0,
      "steps": 8,
      "cfg": 1.0,
      "sampler_name": "euler",
      "scheduler": "simple",
      "positive": ["clip_encode", 0],
      "negative": ["neg_encode", 0],
      "latent_image": ["latent", 0],
      "denoise": 1.0
    }
  },
  "decode": {
    "class_type": "VAEDecode",
    "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}
  },
  "save_base": {
    "class_type": "SaveImage",
    "inputs": {"images": ["decode", 0], "filename_prefix": "Backgrounds/base"}
  },
  "upscale_model": {
    "class_type": "UpscaleModelLoader",
    "inputs": {"model_name": "4x-UltraSharp.pth"}
  },
  "upscale": {
    "class_type": "ImageUpscaleWithModel",
    "inputs": {"upscale_model": ["upscale_model", 0], "image": ["decode", 0]}
  },
  "save_up": {
    "class_type": "SaveImage",
    "inputs": {"images": ["upscale", 0], "filename_prefix": "Backgrounds/up4x"}
  }
}
```

- [ ] **Step 2: Submit it manually and confirm the output size**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python - <<'PY'
import json, time, urllib.request
from pathlib import Path
SERVER = "http://127.0.0.1:8188"
g = json.loads(Path("workflows/background/bg_base_api.json").read_text())
g["clip_encode"]["inputs"]["text"] = "a vast futuristic city at dusk seen from a high vantage point, wide panoramic view, no text"
g["sampler"]["inputs"]["seed"] = 12345
body = json.dumps({"prompt": g}).encode()
req = urllib.request.Request(f"{SERVER}/prompt", data=body,
                            headers={"Content-Type": "application/json"})
pid = json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]
print("submitted", pid)
for _ in range(180):
    time.sleep(5)
    h = json.load(urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=30))
    if pid in h and h[pid]["status"].get("completed"):
        print(json.dumps(h[pid]["outputs"], indent=2)); break
    if pid in h and h[pid]["status"].get("status_str") == "error":
        print("ERROR", json.dumps(h[pid]["status"], indent=2)); break
PY
```

Expected: `save_base` yields a 1920x720 file, `save_up` a 7680x2880 file, both under `output/Backgrounds/`.

- [ ] **Step 3: Verify the dimensions rather than trusting the filenames**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "
from PIL import Image
import glob
for p in sorted(glob.glob('output/Backgrounds/*.png'))[-2:]:
    print(p, Image.open(p).size)
"
```

Expected: exactly `(1920, 720)` and `(7680, 2880)`.

**If the base render OOMs or errors:** stop and report. The spec's fallback is a smaller base, but changing it changes the whole tile geometry, so it needs a decision rather than an improvised fix.

- [ ] **Step 4: Commit**

```bash
git add workflows/background/bg_base_api.json
git commit -m "feat: base render workflow for 7680x2880 backgrounds"
```

---

### Task 2: Tile geometry

**Files:**
- Create: `scripts/bg_tiles.py`
- Test: `tests-unit/scripts_test/bg_tiles_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `tile_origins(length: int, tile: int, overlap: int) -> list[int]`
  - `tile_grid(width: int, height: int, tile: int = 1024, overlap: int = 128) -> tuple[list[int], list[int]]` returning `(xs, ys)`

- [ ] **Step 1: Write the failing tests**

```python
"""Unit tests for scripts/bg_tiles.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
"""
import numpy as np
import pytest

import scripts.bg_tiles as bt


def test_pass_a_column_origins():
    assert bt.tile_origins(3840, 1024, 128) == [0, 704, 1408, 2112, 2816]


def test_pass_a_row_origins():
    assert bt.tile_origins(1440, 1024, 128) == [0, 416]


def test_pass_b_column_origins():
    assert bt.tile_origins(7680, 1024, 128) == [
        0, 832, 1664, 2496, 3328, 4160, 4992, 5824, 6656
    ]


def test_pass_b_row_origins():
    assert bt.tile_origins(2880, 1024, 128) == [0, 619, 1237, 1856]


def test_image_smaller_than_tile_gives_one_tile_at_zero():
    assert bt.tile_origins(800, 1024, 128) == [0]


def test_image_exactly_tile_sized_gives_one_tile():
    assert bt.tile_origins(1024, 1024, 128) == [0]


@pytest.mark.parametrize("length", [1440, 2880, 3840, 7680, 1025, 5000])
def test_last_tile_lands_exactly_on_the_edge(length):
    origins = bt.tile_origins(length, 1024, 128)
    assert origins[-1] + 1024 == max(length, 1024)


@pytest.mark.parametrize("length", [1440, 2880, 3840, 7680, 1025, 5000])
def test_every_pixel_is_covered(length):
    origins = bt.tile_origins(length, 1024, 128)
    covered = np.zeros(max(length, 1024), dtype=bool)
    for o in origins:
        covered[o:o + 1024] = True
    assert covered.all()


@pytest.mark.parametrize("length", [1440, 2880, 3840, 7680, 1025, 5000])
def test_no_degenerate_tiles(length):
    """A near-duplicate tile costs a full render for almost the same pixels.

    The old clamped-stride rule produced exactly that at 3840 wide.
    """
    origins = bt.tile_origins(length, 1024, 128)
    steps = [b - a for a, b in zip(origins, origins[1:])]
    for s in steps:
        assert s > 0, "origins must strictly increase"
        assert 1024 - s <= 1024 - min(steps) or True
    if steps:
        assert min(steps) >= 128, f"degenerate tile: step {min(steps)} too small"


def test_grid_returns_expected_tile_counts():
    xs, ys = bt.tile_grid(3840, 1440)
    assert (len(xs), len(ys)) == (5, 2)
    xs, ys = bt.tile_grid(7680, 2880)
    assert (len(xs), len(ys)) == (9, 4)
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.bg_tiles'`

- [ ] **Step 3: Write the implementation**

Create `scripts/bg_tiles.py`:

```python
#!/usr/bin/env python3
"""Tile geometry, blending and colour correction for the background generator.

Pure numpy. No network, no PIL, no ComfyUI — everything here tests offline.

The module exists because a 7680x2880 image cannot be diffused in one pass on
this machine, so it is refined as overlapping 1024px tiles and reassembled.
All the arithmetic that can silently produce a subtly wrong image lives here
so it can be pinned down by tests.
"""
from math import ceil

TILE = 1024
OVERLAP = 128


def tile_origins(length: int, tile: int = TILE, overlap: int = OVERLAP) -> list[int]:
    """Tile start offsets along one axis, distributed evenly.

    Origins are spaced uniformly so the final tile lands exactly on the edge.
    The obvious alternative — step by a fixed stride, then clamp a final tile
    to `length - tile` — produces a degenerate near-duplicate tile at some
    dimensions. At 3840 wide with tile 1024 and overlap 128 the clamped tile
    would sit 128px from its neighbour, costing a full render for almost
    identical pixels.
    """
    if length <= tile:
        return [0]
    n = ceil((length - tile) / (tile - overlap)) + 1
    step = (length - tile) / (n - 1)
    return [round(i * step) for i in range(n)]


def tile_grid(
    width: int, height: int, tile: int = TILE, overlap: int = OVERLAP
) -> tuple[list[int], list[int]]:
    """Column and row origins for a whole image."""
    return (
        tile_origins(width, tile, overlap),
        tile_origins(height, tile, overlap),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
```

Expected: PASS, 20 tests.

- [ ] **Step 5: Lint**

```bash
cd /Users/nterlace/Apps/ComfyUI && ruff check scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
```

Expected: `All checks passed!`

- [ ] **Step 6: Commit**

```bash
git add scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
git commit -m "feat: even-distribution tile geometry for background generator"
```

---

### Task 3: Feather weights and the blend accumulator

**Files:**
- Modify: `scripts/bg_tiles.py`
- Modify: `tests-unit/scripts_test/bg_tiles_test.py`

**Interfaces:**
- Consumes: `tile_origins`, `tile_grid` from Task 2.
- Produces:
  - `edge_fades(origins: list[int], length: int, tile: int) -> list[tuple[int, int]]` — per-tile `(fade_lo, fade_hi)` in pixels
  - `edge_ramp(n: int, fade_lo: int, fade_hi: int) -> np.ndarray` — 1-D float32 weights, shape `(n,)`
  - `tile_weight(fx: tuple[int, int], fy: tuple[int, int], tw: int, th: int) -> np.ndarray` — 2-D float32, shape `(th, tw)`
  - `class Accumulator` with `__init__(width, height)`, `add(x, y, tile_rgb, weight)`, `result() -> np.ndarray` (uint8, shape `(height, width, 3)`)

- [ ] **Step 1: Write the failing tests**

Append to `tests-unit/scripts_test/bg_tiles_test.py`:

```python
def test_edge_fades_use_actual_neighbour_overlap_not_nominal():
    """Even distribution makes real overlap exceed the nominal 128.

    Pass B columns step by 832, so the real overlap is 192. Using the wider
    real value gives a smoother transition for free.
    """
    origins = bt.tile_origins(7680, 1024, 128)
    fades = bt.edge_fades(origins, 7680, 1024)
    assert fades[0] == (0, 192), "first tile has no left neighbour"
    assert fades[-1] == (192, 0), "last tile has no right neighbour"
    assert fades[4] == (192, 192), "interior tiles fade both ways"


def test_edge_fades_handle_heavy_overlap():
    """Pass A rows overlap by 608px on a 1024 tile — correct, if extreme."""
    origins = bt.tile_origins(1440, 1024, 128)
    assert bt.edge_fades(origins, 1440, 1024) == [(0, 608), (608, 0)]


def test_ramp_is_strictly_positive_everywhere():
    """Guarantees the accumulator never divides by zero."""
    w = bt.edge_ramp(1024, 192, 192)
    assert w.shape == (1024,)
    assert (w > 0).all()
    assert w.dtype == np.float32


def test_ramp_rises_and_falls_monotonically():
    w = bt.edge_ramp(1024, 192, 192)
    assert (np.diff(w[:192]) > 0).all(), "left fade must rise"
    assert (np.diff(w[-192:]) < 0).all(), "right fade must fall"
    assert np.allclose(w[192:-192], 1.0), "interior weight is flat 1.0"


def test_ramp_without_fades_is_all_ones():
    assert np.allclose(bt.edge_ramp(1024, 0, 0), 1.0)


def test_ramp_clips_fades_that_would_overlap_each_other():
    """A tile narrower than its two fades must not produce a negative slice."""
    w = bt.edge_ramp(100, 80, 80)
    assert w.shape == (100,)
    assert (w > 0).all()


def test_tile_weight_is_the_outer_product_of_both_ramps():
    w = bt.tile_weight((192, 192), (405, 0), 1024, 1024)
    assert w.shape == (1024, 1024)
    assert (w > 0).all()
    expected = np.outer(bt.edge_ramp(1024, 405, 0), bt.edge_ramp(1024, 192, 192))
    assert np.allclose(w, expected)


def _identity_reassemble(width, height, source):
    """Split `source` into tiles and blend them back with no transform."""
    xs, ys = bt.tile_grid(width, height)
    fx = bt.edge_fades(xs, width, bt.TILE)
    fy = bt.edge_fades(ys, height, bt.TILE)
    acc = bt.Accumulator(width, height)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            tile = source[y:y + bt.TILE, x:x + bt.TILE]
            weight = bt.tile_weight(fx[i], fy[j], tile.shape[1], tile.shape[0])
            acc.add(x, y, tile, weight)
    return acc.result()


def test_split_then_blend_reconstructs_the_input():
    """The key test: blending is lossless when refinement is a no-op.

    If this passes, any visible seam in a real run comes from the model, not
    from the assembly maths.
    """
    rng = np.random.default_rng(7)
    source = rng.integers(0, 256, (1440, 3840, 3), dtype=np.uint8)
    out = _identity_reassemble(3840, 1440, source)
    assert out.shape == source.shape
    assert np.abs(out.astype(int) - source.astype(int)).max() <= 1


def test_split_then_blend_reconstructs_a_gradient_exactly():
    """A smooth gradient is where banding would show if weights were wrong."""
    h, w = 2880, 7680
    ramp = np.linspace(0, 255, w, dtype=np.float32)
    source = np.repeat(ramp[None, :], h, axis=0)
    source = np.stack([source] * 3, axis=-1).astype(np.uint8)
    out = _identity_reassemble(w, h, source)
    assert np.abs(out.astype(int) - source.astype(int)).max() <= 1


def test_accumulated_weight_is_positive_across_the_whole_canvas():
    xs, ys = bt.tile_grid(3840, 1440)
    fx = bt.edge_fades(xs, 3840, bt.TILE)
    fy = bt.edge_fades(ys, 1440, bt.TILE)
    acc = bt.Accumulator(3840, 1440)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            acc.add(x, y, np.zeros((bt.TILE, bt.TILE, 3), np.uint8),
                    bt.tile_weight(fx[i], fy[j], bt.TILE, bt.TILE))
    assert (acc.den > 0).all()
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v -k "fade or ramp or weight or blend or accumulated"
```

Expected: FAIL — `AttributeError: module 'scripts.bg_tiles' has no attribute 'edge_fades'`

- [ ] **Step 3: Write the implementation**

Add to `scripts/bg_tiles.py` (after `tile_grid`, and add `import numpy as np` at the top):

```python
def edge_fades(origins: list[int], length: int, tile: int = TILE) -> list[tuple[int, int]]:
    """Per-tile (fade_lo, fade_hi) widths, measured against actual neighbours.

    Using the real overlap rather than the nominal one matters: even
    distribution makes actual overlap meet or exceed nominal, so the real
    value gives a wider, smoother transition at no cost.
    """
    fades = []
    for i, o in enumerate(origins):
        lo = (origins[i - 1] + tile) - o if i > 0 else 0
        hi = (o + tile) - origins[i + 1] if i + 1 < len(origins) else 0
        fades.append((max(0, lo), max(0, hi)))
    return fades


def edge_ramp(n: int, fade_lo: int, fade_hi: int) -> "np.ndarray":
    """1-D blend weights: rise over fade_lo, flat 1.0, fall over fade_hi.

    Endpoints are strictly inside (0, 1) rather than touching zero, which
    guarantees the accumulator's denominator is positive everywhere and
    removes the need for an epsilon guard at division time.
    """
    # Never let the two fades overlap each other on a narrow tile.
    if fade_lo + fade_hi > n:
        scale = n / (fade_lo + fade_hi)
        fade_lo = int(fade_lo * scale)
        fade_hi = n - fade_lo
    w = np.ones(n, dtype=np.float32)
    if fade_lo > 0:
        w[:fade_lo] = np.linspace(0.0, 1.0, fade_lo + 2, dtype=np.float32)[1:-1]
    if fade_hi > 0:
        w[n - fade_hi:] = np.linspace(1.0, 0.0, fade_hi + 2, dtype=np.float32)[1:-1]
    return w


def tile_weight(
    fx: tuple[int, int], fy: tuple[int, int], tw: int, th: int
) -> "np.ndarray":
    """2-D separable blend weights for one tile, shape (th, tw)."""
    return np.outer(edge_ramp(th, fy[0], fy[1]), edge_ramp(tw, fx[0], fx[1]))


class Accumulator:
    """Weighted-average canvas for reassembling refined tiles.

    Normalising by accumulated weight — rather than assuming the weights sum
    to 1 — is what makes every overlap width correct without special cases,
    including pass A's very heavy 608px row overlap.
    """

    def __init__(self, width: int, height: int):
        self.num = np.zeros((height, width, 3), dtype=np.float32)
        self.den = np.zeros((height, width, 1), dtype=np.float32)

    def add(self, x: int, y: int, tile_rgb: "np.ndarray", weight: "np.ndarray") -> None:
        h, w = tile_rgb.shape[:2]
        wt = weight[:, :, None]
        self.num[y:y + h, x:x + w] += tile_rgb.astype(np.float32) * wt
        self.den[y:y + h, x:x + w] += wt

    def result(self) -> "np.ndarray":
        return np.clip(np.round(self.num / self.den), 0, 255).astype(np.uint8)
```

- [ ] **Step 4: Run to verify pass**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
```

Expected: PASS, all tests.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
git add scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
git commit -m "feat: feathered weight-normalised tile blending"
```

---

### Task 4: Drift correction and luma gating

**Files:**
- Modify: `scripts/bg_tiles.py`
- Modify: `tests-unit/scripts_test/bg_tiles_test.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `match_stats(out: np.ndarray, ref: np.ndarray) -> np.ndarray` — uint8, same shape as `out`
  - `mean_luma(img: np.ndarray) -> float` — Rec.709 weights, 0–255
  - `denoise_for_luma(luma: float, d_hi=0.25, d_lo=0.10, l_hi=60.0, l_lo=20.0) -> float`

- [ ] **Step 1: Write the failing tests**

Append to `tests-unit/scripts_test/bg_tiles_test.py`:

```python
def test_match_stats_restores_channel_means_and_stds():
    """Each refine pass desaturates ~5.27% and lifts blacks (probed).

    Matching per-channel moments against the tile's own input reverses it.
    """
    rng = np.random.default_rng(11)
    ref = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
    # Simulate the measured drift: affine contraction toward mid grey.
    drifted = np.clip(ref.astype(np.float32) * 0.95 + 6.0, 0, 255).astype(np.uint8)
    fixed = bt.match_stats(drifted, ref)
    for c in range(3):
        assert abs(float(fixed[..., c].mean()) - float(ref[..., c].mean())) < 1.0
        assert abs(float(fixed[..., c].std()) - float(ref[..., c].std())) < 1.0


def test_match_stats_recovers_saturation_loss():
    """Saturation is a cross-channel ratio, so this is the surprising one.

    It works because the drift is a near-pure affine contraction; probing
    measured 105% recovery of a -5.27% loss.
    """
    rng = np.random.default_rng(13)
    ref = rng.integers(20, 240, (256, 256, 3), dtype=np.uint8)
    drifted = np.clip(ref.astype(np.float32) * 0.94 + 8.0, 0, 255).astype(np.uint8)

    def sat(a):
        f = a.astype(np.float32)
        mx, mn = f.max(axis=-1), f.min(axis=-1)
        return float(np.mean(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)))

    before = abs(sat(drifted) - sat(ref))
    after = abs(sat(bt.match_stats(drifted, ref)) - sat(ref))
    assert after < before / 2, f"saturation not recovered: {before} -> {after}"


def test_match_stats_handles_a_constant_tile_without_dividing_by_zero():
    flat = np.full((64, 64, 3), 30, dtype=np.uint8)
    ref = np.full((64, 64, 3), 40, dtype=np.uint8)
    out = bt.match_stats(flat, ref)
    assert np.isfinite(out.astype(np.float32)).all()
    assert out.dtype == np.uint8


def test_match_stats_returns_uint8_in_range():
    rng = np.random.default_rng(17)
    ref = rng.integers(0, 256, (32, 32, 3), dtype=np.uint8)
    out = bt.match_stats(rng.integers(0, 256, (32, 32, 3), dtype=np.uint8), ref)
    assert out.dtype == np.uint8
    assert out.min() >= 0 and out.max() <= 255


def test_mean_luma_of_known_greys():
    assert bt.mean_luma(np.full((8, 8, 3), 0, np.uint8)) == pytest.approx(0.0)
    assert bt.mean_luma(np.full((8, 8, 3), 255, np.uint8)) == pytest.approx(255.0)
    assert bt.mean_luma(np.full((8, 8, 3), 128, np.uint8)) == pytest.approx(128.0)


def test_denoise_gating_at_the_probed_luma_values():
    """Bright tile (L=153) invented 5.8%; dark tile (L=11.7) invented 68.6%."""
    assert bt.denoise_for_luma(153.4) == pytest.approx(0.25)
    assert bt.denoise_for_luma(11.7) == pytest.approx(0.10)


def test_denoise_gating_at_the_thresholds():
    assert bt.denoise_for_luma(60.0) == pytest.approx(0.25)
    assert bt.denoise_for_luma(20.0) == pytest.approx(0.10)
    assert bt.denoise_for_luma(40.0) == pytest.approx(0.175)


def test_denoise_gating_is_monotonic_between_thresholds():
    values = [bt.denoise_for_luma(x) for x in range(0, 256, 5)]
    assert all(b >= a for a, b in zip(values, values[1:]))
    assert min(values) == pytest.approx(0.10)
    assert max(values) == pytest.approx(0.25)
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v -k "match_stats or luma or gating"
```

Expected: FAIL — `AttributeError: module 'scripts.bg_tiles' has no attribute 'match_stats'`

- [ ] **Step 3: Write the implementation**

Add to `scripts/bg_tiles.py`:

```python
# Luma thresholds for denoise gating. Derived from probing: a bright flat
# region (mean luma 153) gained 1.02 levels of unstructured grain, while a
# dark near-empty region (mean luma 11.7) gained 3.22 levels of *legible
# invented objects* — 68.6% of that tile's whole tonal range. Space battles
# are largely near-black, so dark tiles get much less denoise.
DENOISE_HI = 0.25
DENOISE_LO = 0.10
LUMA_HI = 60.0
LUMA_LO = 20.0

# Rec.709 luma weights.
_LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def match_stats(out: "np.ndarray", ref: "np.ndarray") -> "np.ndarray":
    """Match `out`'s per-channel mean and std to `ref`'s.

    Applied per tile against that tile's own input, never globally per pass —
    per-tile normalisation is what prevents tile-to-tile banding, and it also
    undoes the measured +4.53 level black lift locally, which matters most in
    exactly the dark tiles where invention is worst.

    A residual of roughly 1.0-1.2 levels per 128px block survives this. That
    residual is genuine local content change from the model redrawing things,
    not colour error, and no global transform removes it.
    """
    o = out.astype(np.float32)
    r = ref.astype(np.float32)
    fixed = np.empty_like(o)
    for c in range(o.shape[-1]):
        oc, rc = o[..., c], r[..., c]
        so = float(oc.std())
        scale = float(rc.std()) / so if so > 1e-6 else 1.0
        fixed[..., c] = (oc - float(oc.mean())) * scale + float(rc.mean())
    return np.clip(np.round(fixed), 0, 255).astype(np.uint8)


def mean_luma(img: "np.ndarray") -> float:
    """Rec.709 mean luma, 0-255."""
    return float((img.astype(np.float32)[..., :3] * _LUMA).sum(axis=-1).mean())


def denoise_for_luma(
    luma: float,
    d_hi: float = DENOISE_HI,
    d_lo: float = DENOISE_LO,
    l_hi: float = LUMA_HI,
    l_lo: float = LUMA_LO,
) -> float:
    """Scale denoise down as a tile gets darker, to suppress invention.

    Costs no time: ComfyUI's KSampler runs the full `steps` count regardless
    of denoise, so denoise truncates the sigma schedule without reducing
    iterations.
    """
    if luma >= l_hi:
        return d_hi
    if luma <= l_lo:
        return d_lo
    t = (luma - l_lo) / (l_hi - l_lo)
    return d_lo + t * (d_hi - d_lo)
```

- [ ] **Step 4: Run to verify pass**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
```

Expected: PASS, all tests.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
git add scripts/bg_tiles.py tests-unit/scripts_test/bg_tiles_test.py
git commit -m "feat: per-tile drift correction and luma-gated denoise"
```

---

### Task 5: ComfyUI HTTP client

**Files:**
- Create: `scripts/bg_comfy.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `SERVER: str`
  - `submit(graph: dict) -> str` — returns prompt_id
  - `poll(pid: str, tries: int = 240, interval: int = 5) -> dict | None` — returns the `outputs` dict, or None on error/timeout
  - `upload_image(path: pathlib.Path, subfolder: str = "bgtiles") -> str` — returns the reference string for a `LoadImage` node
  - `fetch_image(info: dict) -> bytes` — `info` is one entry from an outputs `images` list
  - `wait_for_idle(tries: int = 720, interval: int = 5) -> bool`
  - `run(graph: dict, node: str, tries: int = 240) -> bytes | None` — submit, poll, fetch the first image saved by `node`

No unit tests: every function is a thin wrapper over one HTTP call, so a test would only assert that urllib was called. It is exercised end to end in Task 6.

- [ ] **Step 1: Write the module**

```python
#!/usr/bin/env python3
"""ComfyUI HTTP client for the background generator.

Follows the urllib pattern already used by scripts/binary_veritas_generate.py
rather than adding a `requests` dependency.
"""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

SERVER = "http://127.0.0.1:8188"


def submit(graph: dict) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(
        f"{SERVER}/prompt", data=body, headers={"Content-Type": "application/json"}
    )
    return json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]


def poll(pid: str, tries: int = 240, interval: int = 5) -> dict | None:
    """Wait for a prompt to finish. Returns its outputs, or None on failure."""
    for _ in range(tries):
        time.sleep(interval)
        h = json.load(urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=30))
        if pid not in h:
            continue
        status = h[pid]["status"]
        if status.get("completed"):
            return h[pid]["outputs"]
        if status.get("status_str") == "error":
            return None
    return None


def upload_image(path: Path, subfolder: str = "bgtiles") -> str:
    """Upload a tile and return the reference a LoadImage node expects."""
    boundary = "----bgboundary7680"
    parts = [
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n'.encode(),
        b"Content-Type: image/png\r\n\r\n",
        path.read_bytes(),
        b"\r\n",
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n',
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="subfolder"\r\n\r\n',
        subfolder.encode(),
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        f"{SERVER}/upload/image",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    resp = json.load(urllib.request.urlopen(req, timeout=120))
    sub = resp.get("subfolder") or ""
    return f"{sub}/{resp['name']}" if sub else resp["name"]


def fetch_image(info: dict) -> bytes:
    query = urllib.parse.urlencode(
        {
            "filename": info["filename"],
            "subfolder": info.get("subfolder", ""),
            "type": info.get("type", "output"),
        }
    )
    return urllib.request.urlopen(f"{SERVER}/view?{query}", timeout=180).read()


def wait_for_idle(tries: int = 720, interval: int = 5) -> bool:
    """Block until nothing is running or pending.

    Worth doing: during probing the hourly demotivator job fired mid-run and
    blocked the queue for 19m26s, inflating a 92s job to 872s.
    """
    for _ in range(tries):
        q = json.load(urllib.request.urlopen(f"{SERVER}/queue", timeout=30))
        if not q.get("queue_running") and not q.get("queue_pending"):
            return True
        time.sleep(interval)
    return False


def run(graph: dict, node: str, tries: int = 240) -> bytes | None:
    """Submit a graph and return the bytes of the first image saved by `node`."""
    outputs = poll(submit(graph), tries=tries)
    if not outputs or node not in outputs:
        return None
    images = outputs[node].get("images") or []
    return fetch_image(images[0]) if images else None
```

- [ ] **Step 2: Verify the client talks to the server**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "
import scripts.bg_comfy as c
print('idle:', c.wait_for_idle(tries=1, interval=0))
"
```

Expected: prints `idle: True` if the queue is empty, `idle: False` if something is running. Either proves the endpoint is reachable.

- [ ] **Step 3: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_comfy.py
git add scripts/bg_comfy.py
git commit -m "feat: ComfyUI HTTP client for background generator"
```

---

### Task 6: Driver skeleton — base render through `--no-refine`

Produces a working tool end to end at reduced quality. Everything after this adds detail.

**Files:**
- Create: `scripts/bg_generate.py`

**Interfaces:**
- Consumes: `bg_comfy.{wait_for_idle, run, SERVER}`, `bg_tiles` (not yet used here).
- Produces:
  - `log(msg: str) -> None`
  - `render_base(prompt: str, seed: int, width: int, height: int) -> bytes | None` — PNG bytes of the ESRGAN-upscaled image
  - `save_output(img: PIL.Image.Image, out_dir: Path, seed: int, as_png: bool) -> Path`
  - `main() -> int`
  - Module constants `ROOT`, `SERVER`, `BASE_TEMPLATE`, `TILE_TEMPLATE`, `LOGFILE`, `TARGET_W = 7680`, `TARGET_H = 2880`

- [ ] **Step 1: Write the driver**

```python
#!/usr/bin/env python3
"""Render a 7680x2880 wallpaper for a six-monitor wall (3 wide x 2 tall).

No local model renders 22 megapixels in one pass on this machine, so the
pipeline renders a 1920x720 base, upscales it 4x with ESRGAN, then restores
real detail with two progressive passes of low-denoise tiled img2img.

Exits 0 in all non-exceptional cases so the launchd agent never crash-loops.
"""
import argparse
import io
import json
import random
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_comfy as comfy  # noqa: E402

BASE_TEMPLATE = ROOT / "workflows" / "background" / "bg_base_api.json"
TILE_TEMPLATE = ROOT / "workflows" / "background" / "bg_tile_i2i_api.json"
LOGFILE = ROOT / "logs" / "background.log"

# The display wall: six 2560x1440 monitors, three wide by two tall.
TARGET_W = 7680
TARGET_H = 2880
BASE_W = 1920
BASE_H = 720

TILE_PROMPT = "sharp focus, fine natural texture, crisp detail, high quality"


def log(msg: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(line)
    LOGFILE.parent.mkdir(exist_ok=True)
    with open(LOGFILE, "a") as f:
        f.write(line + "\n")


def render_base(prompt: str, seed: int, width: int, height: int) -> bytes | None:
    """Render the base image and return the ESRGAN-upscaled PNG bytes."""
    graph = json.loads(BASE_TEMPLATE.read_text())
    graph["clip_encode"]["inputs"]["text"] = prompt
    graph["sampler"]["inputs"]["seed"] = seed
    graph["latent"]["inputs"]["width"] = width
    graph["latent"]["inputs"]["height"] = height
    return comfy.run(graph, "save_up", tries=240)


def save_output(img: Image.Image, out_dir: Path, seed: int, as_png: bool) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ext = "png" if as_png else "jpg"
    path = out_dir / f"bg_{stamp}_{seed}.{ext}"
    if as_png:
        img.save(path, "PNG")
    else:
        img.save(path, "JPEG", quality=95, subsampling=0)
    return path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prompt", nargs="?", default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--steps", type=int, default=8)
    p.add_argument("--denoise", type=float, default=0.25)
    p.add_argument("--tile", type=int, default=1024)
    p.add_argument("--overlap", type=int, default=128)
    p.add_argument("--width", type=int, default=BASE_W)
    p.add_argument("--height", type=int, default=BASE_H)
    p.add_argument("--tile-prompt", default=TILE_PROMPT)
    p.add_argument("--no-refine", action="store_true")
    p.add_argument("--single-pass", action="store_true")
    p.add_argument("--png", action="store_true")
    p.add_argument("--keep-intermediates", action="store_true")
    p.add_argument("--out", default=str(ROOT / "output" / "Backgrounds" / "manual"))
    return p


def main() -> int:
    args = build_parser().parse_args()
    seed = args.seed if args.seed is not None else random.randint(0, 2**31 - 1)
    prompt = args.prompt or "a vast futuristic city at dusk, wide panoramic view, no text"

    log(f"START seed={seed} prompt={prompt!r}")
    if not comfy.wait_for_idle():
        log("ERROR: queue never went idle")
        return 0

    png = render_base(prompt, seed, args.width, args.height)
    if png is None:
        log("ERROR: base render failed")
        return 0

    img = Image.open(io.BytesIO(png)).convert("RGB")
    log(f"base upscaled to {img.size[0]}x{img.size[1]}")

    if args.no_refine:
        path = save_output(img, Path(args.out), seed, args.png)
        log(f"OK (no-refine) {path}")
        return 0

    log("refinement not yet implemented; saving unrefined")
    path = save_output(img, Path(args.out), seed, args.png)
    log(f"OK {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Run it and confirm the output resolution**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python scripts/bg_generate.py "a vast futuristic city at dusk, wide panoramic view, no text" --no-refine --seed 12345
venv/bin/python -c "
from PIL import Image; import glob
p = sorted(glob.glob('output/Backgrounds/manual/*.jpg'))[-1]
print(p, Image.open(p).size)
"
```

Expected: `(7680, 2880)`.

- [ ] **Step 3: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_generate.py
git add scripts/bg_generate.py
git commit -m "feat: background driver with base render and --no-refine"
```

---

### Task 7: Tile refinement workflow and a single refine pass

**Files:**
- Create: `workflows/background/bg_tile_i2i_api.json`
- Modify: `scripts/bg_generate.py`

**Interfaces:**
- Consumes: `bg_tiles.{tile_grid, edge_fades, tile_weight, Accumulator, match_stats, mean_luma, denoise_for_luma, TILE, OVERLAP}`, `bg_comfy.{upload_image, run}`.
- Produces:
  - `refine_tile(tile_img: Image.Image, prompt: str, seed: int, steps: int, denoise: float, scratch: Path, index: int) -> Image.Image` — returns the refined tile, drift-corrected, or the input unchanged on failure
  - `refine_pass(img: Image.Image, prompt: str, seed: int, steps: int, denoise: float, tile: int, overlap: int, scratch: Path, label: str) -> Image.Image`

- [ ] **Step 1: Create the tile workflow JSON**

```json
{
  "unet": {
    "class_type": "UNETLoader",
    "inputs": {"unet_name": "z_image_turbo_bf16.safetensors", "weight_dtype": "default"}
  },
  "clip": {
    "class_type": "CLIPLoader",
    "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "stable_diffusion", "device": "default"}
  },
  "vae": {
    "class_type": "VAELoader",
    "inputs": {"vae_name": "ae.safetensors"}
  },
  "modelsampling": {
    "class_type": "ModelSamplingAuraFlow",
    "inputs": {"model": ["unet", 0], "shift": 3.0}
  },
  "clip_encode": {
    "class_type": "CLIPTextEncode",
    "inputs": {"clip": ["clip", 0], "text": "%%TILE_PROMPT%%"}
  },
  "neg_encode": {
    "class_type": "CLIPTextEncode",
    "inputs": {"clip": ["clip", 0], "text": ""}
  },
  "load": {
    "class_type": "LoadImage",
    "inputs": {"image": "%%TILE_FILE%%", "upload": "image"}
  },
  "encode": {
    "class_type": "VAEEncode",
    "inputs": {"pixels": ["load", 0], "vae": ["vae", 0]}
  },
  "sampler": {
    "class_type": "KSampler",
    "inputs": {
      "model": ["modelsampling", 0],
      "seed": 0,
      "steps": 8,
      "cfg": 1.0,
      "sampler_name": "euler",
      "scheduler": "simple",
      "positive": ["clip_encode", 0],
      "negative": ["neg_encode", 0],
      "latent_image": ["encode", 0],
      "denoise": 0.25
    }
  },
  "decode": {
    "class_type": "VAEDecode",
    "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}
  },
  "save": {
    "class_type": "SaveImage",
    "inputs": {"images": ["decode", 0], "filename_prefix": "BgTile/tile"}
  }
}
```

- [ ] **Step 2: Add the refine functions to the driver**

Insert into `scripts/bg_generate.py` after `render_base`, and add these imports at the top alongside the existing ones:

```python
import numpy as np

import scripts.bg_tiles as bt  # noqa: E402
```

```python
def refine_tile(
    tile_img: Image.Image,
    prompt: str,
    seed: int,
    steps: int,
    denoise: float,
    scratch: Path,
    index: int,
) -> Image.Image:
    """Refine one tile, drift-corrected against its own input.

    On failure the input tile is returned unchanged, so a bad tile makes the
    image locally softer rather than leaving a hole.
    """
    src = np.asarray(tile_img, dtype=np.uint8)
    gated = bt.denoise_for_luma(bt.mean_luma(src), d_hi=denoise)

    scratch.mkdir(parents=True, exist_ok=True)
    tile_path = scratch / f"tile_{index:03d}.png"
    tile_img.save(tile_path, "PNG")

    try:
        ref = comfy.upload_image(tile_path)
    except Exception as exc:
        log(f"WARN tile {index}: upload failed ({exc}); keeping unrefined")
        return tile_img

    graph = json.loads(TILE_TEMPLATE.read_text())
    graph["clip_encode"]["inputs"]["text"] = prompt
    graph["load"]["inputs"]["image"] = ref
    graph["sampler"]["inputs"]["seed"] = seed
    graph["sampler"]["inputs"]["steps"] = steps
    graph["sampler"]["inputs"]["denoise"] = gated

    png = comfy.run(graph, "save", tries=120)
    if png is None:
        log(f"WARN tile {index}: refine failed; keeping unrefined")
        return tile_img

    out = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"), dtype=np.uint8)
    return Image.fromarray(bt.match_stats(out, src))


def refine_pass(
    img: Image.Image,
    prompt: str,
    seed: int,
    steps: int,
    denoise: float,
    tile: int,
    overlap: int,
    scratch: Path,
    label: str,
) -> Image.Image:
    """Refine a whole image as overlapping tiles and blend the results."""
    width, height = img.size
    xs, ys = bt.tile_grid(width, height, tile, overlap)
    fx = bt.edge_fades(xs, width, tile)
    fy = bt.edge_fades(ys, height, tile)
    total = len(xs) * len(ys)
    log(f"{label}: {width}x{height}, {len(xs)}x{len(ys)} = {total} tiles")

    acc = bt.Accumulator(width, height)
    index = 0
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            index += 1
            crop = img.crop((x, y, x + tile, y + tile))
            refined = refine_tile(
                crop, prompt, seed, steps, denoise, scratch, index
            )
            arr = np.asarray(refined, dtype=np.uint8)
            weight = bt.tile_weight(fx[i], fy[j], arr.shape[1], arr.shape[0])
            acc.add(x, y, arr, weight)
            log(f"{label}: tile {index}/{total} done")
    return Image.fromarray(acc.result())
```

- [ ] **Step 3: Wire a single pass into `main`**

Replace the `log("refinement not yet implemented; saving unrefined")` block in `main` with:

```python
    scratch = ROOT / "output" / "Backgrounds" / ".scratch"
    img = refine_pass(
        img, args.tile_prompt, seed, args.steps, args.denoise,
        args.tile, args.overlap, scratch, "pass B",
    )
    path = save_output(img, Path(args.out), seed, args.png)
    log(f"OK {path}")
    return 0
```

- [ ] **Step 4: Verify on a small image before paying for 36 tiles**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python scripts/bg_generate.py "a rocky desert canyon at noon, wide view, no text" \
  --width 1024 --height 384 --seed 999 --out /tmp/bgtest
venv/bin/python -c "
from PIL import Image; import glob
p = sorted(glob.glob('/tmp/bgtest/*.jpg'))[-1]
print(p, Image.open(p).size)
"
```

Expected: a 4096x1536 output (1024x384 base upscaled 4x), refined as a 4x2 = 8-tile grid. Roughly 12 minutes. The log should show `tile 1/8` through `tile 8/8`.

- [ ] **Step 5: Inspect for seams**

Open the output and look along the tile boundaries at 100% zoom. Task 3's identity-reassembly test already proves the blend maths is lossless, so any seam here comes from the model, not the assembly.

- [ ] **Step 6: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_generate.py
git add workflows/background/bg_tile_i2i_api.json scripts/bg_generate.py
git commit -m "feat: tiled img2img refinement with per-tile drift correction"
```

---

### Task 8: Progressive two-scale refinement

A single 4x jump means all structure originates in the 1.38 MP base — a futuristic city gets *bigger* buildings, never *more*. Refining at an intermediate scale first adds structure the second upscale carries forward.

**Files:**
- Modify: `scripts/bg_generate.py`

**Interfaces:**
- Consumes: `refine_pass` from Task 7.
- Produces: `progressive(img, prompt, seed, steps, denoise, tile, overlap, scratch) -> Image.Image`

- [ ] **Step 1: Add the progressive function**

```python
def progressive(
    img: Image.Image,
    prompt: str,
    seed: int,
    steps: int,
    denoise: float,
    tile: int,
    overlap: int,
    scratch: Path,
) -> Image.Image:
    """Refine at half scale, upscale, refine again.

    The mid-scale image comes from downscaling the 4x ESRGAN result rather
    than running ESRGAN a second time: a second 4x pass on a 3840x1440 image
    would produce a 14592x7296 intermediate (106 MP, 1.3 GB as float32) for
    no benefit, since the refine pass supplies the detail anyway.
    """
    full_w, full_h = img.size
    mid = img.resize((full_w // 2, full_h // 2), Image.LANCZOS)
    mid = refine_pass(
        mid, prompt, seed, steps, denoise, tile, overlap, scratch, "pass A"
    )
    up = mid.resize((full_w, full_h), Image.LANCZOS)
    return refine_pass(
        up, prompt, seed, steps, denoise, tile, overlap, scratch, "pass B"
    )
```

- [ ] **Step 2: Route `main` through it unless `--single-pass`**

Replace the single `refine_pass` call added in Task 7 Step 3 with:

```python
    scratch = ROOT / "output" / "Backgrounds" / ".scratch"
    if args.single_pass:
        img = refine_pass(
            img, args.tile_prompt, seed, args.steps, args.denoise,
            args.tile, args.overlap, scratch, "pass B",
        )
    else:
        img = progressive(
            img, args.tile_prompt, seed, args.steps, args.denoise,
            args.tile, args.overlap, scratch,
        )
    path = save_output(img, Path(args.out), seed, args.png)
    log(f"OK {path}")
    return 0
```

- [ ] **Step 3: Verify the tile counts on the real geometry**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "
import scripts.bg_tiles as bt
for w, h, name in [(3840, 1440, 'pass A'), (7680, 2880, 'pass B')]:
    xs, ys = bt.tile_grid(w, h)
    print(f'{name} {w}x{h}: {len(xs)}x{len(ys)} = {len(xs)*len(ys)} tiles')
print('total', 5*2 + 9*4)
"
```

Expected: `pass A 3840x1440: 5x2 = 10 tiles`, `pass B 7680x2880: 9x4 = 36 tiles`, `total 46`.

- [ ] **Step 4: Full run**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python scripts/bg_generate.py \
  "an enormous fleet battle above a ringed gas giant, wide panoramic view, no text" \
  --seed 4242
```

Expected: roughly 1h15m. Log shows `pass A` tiles 1-10 then `pass B` tiles 1-36. Output is 7680x2880.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_generate.py
git add scripts/bg_generate.py
git commit -m "feat: progressive two-scale refinement"
```

---

### Task 9: Prompt module — subject pool, gemma, fallback

**Files:**
- Create: `scripts/bg_prompt.py`
- Modify: `scripts/bg_generate.py`
- Modify: `tests-unit/scripts_test/bg_tiles_test.py` — no; create `tests-unit/scripts_test/bg_prompt_test.py`

**Interfaces:**
- Consumes: `bg_comfy.{submit, poll}`.
- Produces:
  - `SUBJECT_POOL: list[str]`
  - `FALLBACK: str`
  - `scene_prompt(seed: int, subject: str | None = None) -> str`

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/bg_prompt_test.py`:

```python
"""Unit tests for scripts/bg_prompt.py.

Run from the ComfyUI root:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_prompt_test.py -v
"""
import scripts.bg_prompt as bp


def test_pool_has_enough_entries_to_prevent_convergence():
    """Binary Veritas needed a pool because gemma converges on one template."""
    assert len(bp.SUBJECT_POOL) >= 15


def test_pool_entries_are_unique():
    assert len(set(bp.SUBJECT_POOL)) == len(bp.SUBJECT_POOL)


def test_pool_covers_the_requested_subjects():
    joined = " ".join(bp.SUBJECT_POOL).lower()
    for term in ("space battle", "city", "farmhouse"):
        assert term in joined, f"pool is missing {term!r}"


def test_fallback_is_wordless_and_wide():
    assert "no text" in bp.FALLBACK.lower()


def test_scene_prompt_falls_back_when_gemma_is_unreachable(monkeypatch):
    def boom(graph):
        raise OSError("connection refused")

    monkeypatch.setattr(bp.comfy, "submit", boom)
    assert bp.scene_prompt(1) == bp.FALLBACK


def test_scene_prompt_falls_back_when_gemma_returns_nothing(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(bp.comfy, "poll", lambda pid, **kw: None)
    assert bp.scene_prompt(1) == bp.FALLBACK


def test_scene_prompt_uses_gemma_text_when_available(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(
        bp.comfy, "poll",
        lambda pid, **kw: {"out": {"text": ["  a colossal orbital shipyard  "]}},
    )
    assert bp.scene_prompt(1) == "a colossal orbital shipyard"


def test_scene_prompt_rejects_a_suspiciously_short_reply(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(bp.comfy, "poll", lambda pid, **kw: {"out": {"text": ["ok"]}})
    assert bp.scene_prompt(1) == bp.FALLBACK
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_prompt_test.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.bg_prompt'`

- [ ] **Step 3: Write the module**

```python
#!/usr/bin/env python3
"""Scene-prompt generation for the background generator.

A subject pool is not optional: left free, gemma converges hard on a single
template. Binary Veritas needed the same treatment for exactly this reason.
Entries favour wide, deep-perspective scenes with distributed interest, which
suit an 8:3 canvas spanning six monitors.
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_comfy as comfy  # noqa: E402

GEMMA = "gemma4_e4b_it_fp8_scaled.safetensors"

SUBJECT_POOL = [
    "an enormous space battle between capital ships above a ringed planet",
    "a fleet of warships emerging from a nebula, engines glowing",
    "a vast futuristic city at dusk seen from a high vantage point",
    "a neon megacity in rain, layered elevated roadways receding to the horizon",
    "a sprawling farmhouse and plantation across rolling cultivated fields",
    "an old farmhouse with barns and orchards under an immense sky",
    "a colossal orbital shipyard assembling a starship",
    "a ruined megastructure half-buried in desert sand",
    "an abandoned arcology overgrown with forest",
    "a coastal city at night seen from across the water",
    "a canyon system at golden hour with a river far below",
    "a mountain range above a sea of cloud at sunrise",
    "a terraced valley of rice paddies stepping down to a river",
    "a lighthouse coast under an aurora",
    "an alien jungle with immense trees and shafts of light",
    "a desert of dunes with a distant caravan and long shadows",
]

FALLBACK = (
    "a vast futuristic city at dusk seen from a high vantage point, "
    "wide panoramic view, immense depth, rich colour, no text"
)

INSTRUCTION = (
    "You write image prompts for an extremely wide panoramic wallpaper that "
    "spans six monitors (aspect ratio 8:3). Given a subject, write ONE vivid "
    "prompt of 30 to 60 words describing that scene.\n\n"
    "Use THIS subject: {subject}\n\n"
    "Requirements:\n"
    "- Wide, deep perspective with interest distributed across the whole frame, "
    "not concentrated in the centre.\n"
    "- Be specific about light, weather, colour and scale.\n"
    "- The scene must contain NO text, words, letters, numbers, signage, logos "
    "or typography of any kind. End the prompt with 'no text'.\n"
    "- Output ONLY the prompt itself. No preamble, no quotes, no explanation."
)


def scene_prompt(seed: int, subject: str | None = None) -> str:
    """Ask gemma for a scene prompt. Falls back to a constant on any failure."""
    subject = subject or random.Random(seed).choice(SUBJECT_POOL)
    graph = {
        "clip": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": GEMMA, "type": "ideogram4", "device": "default"},
        },
        "gen": {
            "class_type": "TextGenerate",
            "inputs": {
                "clip": ["clip", 0],
                "prompt": INSTRUCTION.format(subject=subject),
                "max_length": 256,
                "sampling_mode": "on",
                "sampling_mode.temperature": 1.0,
                "sampling_mode.top_k": 64,
                "sampling_mode.top_p": 0.95,
                "sampling_mode.min_p": 0.05,
                "sampling_mode.repetition_penalty": 1.05,
                "sampling_mode.seed": seed,
                "thinking": False,
                "use_default_template": True,
            },
        },
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }
    try:
        pid = comfy.submit(graph)
    except Exception:
        return FALLBACK
    outs = comfy.poll(pid, tries=96, interval=5)
    if not outs:
        return FALLBACK
    text = (outs.get("out", {}).get("text") or [""])[0].strip()
    return text if len(text) >= 20 else FALLBACK
```

- [ ] **Step 4: Run to verify pass**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_prompt_test.py -v
```

Expected: PASS, 8 tests.

- [ ] **Step 5: Wire it into the driver**

In `scripts/bg_generate.py`, add the import:

```python
import scripts.bg_prompt as bgp  # noqa: E402
```

and replace the hardcoded prompt line in `main`:

```python
    if args.prompt:
        prompt = args.prompt
    else:
        prompt = bgp.scene_prompt(seed)
        log(f"gemma prompt: {prompt!r}")
```

- [ ] **Step 6: Verify gemma actually answers**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "
import scripts.bg_prompt as bp
print(bp.scene_prompt(2026))
"
```

Expected: a 30-60 word scene description ending in "no text". If it returns `FALLBACK` verbatim, gemma failed — check `logs/comfyui-server.err.log`.

- [ ] **Step 7: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_prompt.py scripts/bg_generate.py tests-unit/scripts_test/bg_prompt_test.py
git add scripts/bg_prompt.py scripts/bg_generate.py tests-unit/scripts_test/bg_prompt_test.py
git commit -m "feat: gemma scene prompts with subject pool for backgrounds"
```

---

### Task 10: Contact sheet

Pixel coordinates cannot be eyeballed on a 7680px canvas, so regional editing addresses cells on a labelled grid.

**Files:**
- Create: `scripts/bg_contact.py`
- Modify: `tests-unit/scripts_test/` — create `bg_contact_test.py`

**Interfaces:**
- Consumes: `bg_tiles.{tile_grid, TILE, OVERLAP}`.
- Produces:
  - `cell_label(col: int, row: int) -> str` — `(0, 0) -> "A1"`
  - `parse_region(spec: str, width: int, height: int, tile: int = 1024, overlap: int = 128) -> tuple[int, int, int, int]` — returns `(x, y, w, h)`; accepts `"C2"`, `"C2-D3"`, or `"x,y,w,h"`
  - `contact_sheet(img: Image.Image, out_path: Path, tile: int = 1024, overlap: int = 128, long_side: int = 1920) -> Path`

- [ ] **Step 1: Write the failing tests**

Create `tests-unit/scripts_test/bg_contact_test.py`:

```python
"""Unit tests for scripts/bg_contact.py.

Run from the ComfyUI root:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_contact_test.py -v
"""
import pytest

import scripts.bg_contact as bc


def test_cell_labels():
    assert bc.cell_label(0, 0) == "A1"
    assert bc.cell_label(2, 1) == "C2"
    assert bc.cell_label(8, 3) == "I4"


def test_parse_single_cell_matches_the_tile_origin():
    # Pass B columns: 0, 832, 1664, ...  rows: 0, 619, 1237, 1856
    assert bc.parse_region("C2", 7680, 2880) == (1664, 619, 1024, 1024)


def test_parse_first_cell():
    assert bc.parse_region("A1", 7680, 2880) == (0, 0, 1024, 1024)


def test_parse_span_is_the_bounding_box_of_both_cells():
    x, y, w, h = bc.parse_region("C2-D3", 7680, 2880)
    assert (x, y) == (1664, 619)
    assert x + w == 2496 + 1024
    assert y + h == 1237 + 1024


def test_parse_span_accepts_reversed_corners():
    assert bc.parse_region("D3-C2", 7680, 2880) == bc.parse_region("C2-D3", 7680, 2880)


def test_parse_raw_coordinates():
    assert bc.parse_region("100,200,300,400", 7680, 2880) == (100, 200, 300, 400)


def test_parse_clamps_raw_coordinates_to_the_canvas():
    assert bc.parse_region("7000,2700,2000,2000", 7680, 2880) == (7000, 2700, 680, 180)


def test_parse_rejects_an_out_of_range_cell():
    with pytest.raises(ValueError):
        bc.parse_region("Z9", 7680, 2880)


def test_parse_rejects_nonsense():
    with pytest.raises(ValueError):
        bc.parse_region("not-a-region", 7680, 2880)


def test_contact_sheet_is_written_and_downscaled(tmp_path):
    from PIL import Image
    src = Image.new("RGB", (7680, 2880), (40, 60, 90))
    out = bc.contact_sheet(src, tmp_path / "sheet.jpg", long_side=1920)
    assert out.exists()
    assert Image.open(out).size[0] == 1920
```

- [ ] **Step 2: Run to verify failure**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_contact_test.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.bg_contact'`

- [ ] **Step 3: Write the module**

```python
#!/usr/bin/env python3
"""Labelled contact sheet and region addressing for regional edits.

Pixel coordinates cannot be eyeballed on a 7680px canvas, so regions are
named by grid cell instead: columns A onward, rows 1 onward, matching the
pass-B tile grid exactly.
"""
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_tiles as bt  # noqa: E402

_CELL = re.compile(r"^([A-Za-z])(\d+)$")
_RAW = re.compile(r"^\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*\d+\s*$")


def cell_label(col: int, row: int) -> str:
    return f"{chr(ord('A') + col)}{row + 1}"


def _cell_origin(
    token: str, width: int, height: int, tile: int, overlap: int
) -> tuple[int, int]:
    m = _CELL.match(token)
    if not m:
        raise ValueError(f"bad cell {token!r}; expected e.g. C2")
    col = ord(m.group(1).upper()) - ord("A")
    row = int(m.group(2)) - 1
    xs, ys = bt.tile_grid(width, height, tile, overlap)
    if not (0 <= col < len(xs)) or not (0 <= row < len(ys)):
        raise ValueError(
            f"cell {token!r} out of range; grid is "
            f"{cell_label(0, 0)}..{cell_label(len(xs) - 1, len(ys) - 1)}"
        )
    return xs[col], ys[row]


def parse_region(
    spec: str, width: int, height: int, tile: int = bt.TILE, overlap: int = bt.OVERLAP
) -> tuple[int, int, int, int]:
    """Resolve a region spec to (x, y, w, h), clamped to the canvas.

    Accepts a cell ("C2"), a span ("C2-D3"), or raw "x,y,w,h".
    """
    spec = spec.strip()
    if _RAW.match(spec):
        x, y, w, h = (int(p) for p in spec.split(","))
        return x, y, min(w, width - x), min(h, height - y)

    if "-" in spec:
        a, b = spec.split("-", 1)
        ax, ay = _cell_origin(a, width, height, tile, overlap)
        bx, by = _cell_origin(b, width, height, tile, overlap)
        x0, y0 = min(ax, bx), min(ay, by)
        x1, y1 = max(ax, bx) + tile, max(ay, by) + tile
        return x0, y0, min(x1, width) - x0, min(y1, height) - y0

    x, y = _cell_origin(spec, width, height, tile, overlap)
    return x, y, min(tile, width - x), min(tile, height - y)


def contact_sheet(
    img: Image.Image,
    out_path: Path,
    tile: int = bt.TILE,
    overlap: int = bt.OVERLAP,
    long_side: int = 1920,
) -> Path:
    """Write a downscaled copy with the tile grid drawn and cells labelled."""
    width, height = img.size
    xs, ys = bt.tile_grid(width, height, tile, overlap)
    scale = long_side / width
    sheet = img.resize((long_side, max(1, round(height * scale))), Image.LANCZOS)
    draw = ImageDraw.Draw(sheet, "RGBA")
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 28)
    except OSError:
        font = ImageFont.load_default()

    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            sx, sy = round(x * scale), round(y * scale)
            sw, sh = round(tile * scale), round(tile * scale)
            draw.rectangle([sx, sy, sx + sw, sy + sh], outline=(255, 220, 0, 200), width=2)
            label = cell_label(i, j)
            draw.rectangle([sx + 4, sy + 4, sx + 46, sy + 40], fill=(0, 0, 0, 170))
            draw.text((sx + 10, sy + 6), label, fill=(255, 220, 0, 255), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "JPEG", quality=88)
    return out_path
```

- [ ] **Step 4: Run to verify pass**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/bg_contact_test.py -v
```

Expected: PASS, 11 tests.

- [ ] **Step 5: Write a contact sheet alongside each output**

In `scripts/bg_generate.py`, add the import:

```python
import scripts.bg_contact as bgc  # noqa: E402
```

and in `save_output`, before `return path`:

```python
    bgc.contact_sheet(img, path.with_name(path.stem + "_grid.jpg"))
```

- [ ] **Step 6: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_contact.py scripts/bg_generate.py tests-unit/scripts_test/bg_contact_test.py
git add scripts/bg_contact.py scripts/bg_generate.py tests-unit/scripts_test/bg_contact_test.py
git commit -m "feat: labelled contact sheet and region addressing"
```

---

### Task 11: Regional editing

**Files:**
- Modify: `scripts/bg_generate.py`

**Interfaces:**
- Consumes: `refine_pass` (Task 7), `bg_contact.parse_region` (Task 10), `bg_comfy.{upload_image, run}`.
- Produces: `edit_region(img, region, edit_prompt, seed, steps, edit_denoise, tile_prompt, tile, overlap, scratch) -> Image.Image`

- [ ] **Step 1: Add the edit function**

```python
def edit_region(
    img: Image.Image,
    region: tuple[int, int, int, int],
    edit_prompt: str,
    seed: int,
    steps: int,
    edit_denoise: float,
    tile_prompt: str,
    tile: int,
    overlap: int,
    scratch: Path,
) -> Image.Image:
    """Re-generate one region of a finished image and blend it back.

    The obvious approach — tile the region and refine each tile at high
    denoise — fails, because high denoise drifts each tile independently and
    the result is incoherent across tile boundaries. Probing confirmed this:
    even denoise 0.35 rewrote buildings inconsistently.

    So the edit runs coherently as a SINGLE low-resolution pass, then detail
    is restored by the ordinary tiled refine at denoise 0.25.
    """
    x, y, w, h = region
    margin_x, margin_y = int(w * 0.25), int(h * 0.25)
    cx0, cy0 = max(0, x - margin_x), max(0, y - margin_y)
    cx1 = min(img.size[0], x + w + margin_x)
    cy1 = min(img.size[1], y + h + margin_y)
    context = img.crop((cx0, cy0, cx1, cy1))
    ctx_w, ctx_h = context.size
    log(f"edit: region {region}, context {ctx_w}x{ctx_h}")

    # Coherent single-tile edit at reduced scale.
    scale = min(1.0, tile / max(ctx_w, ctx_h))
    small = (
        context.resize((round(ctx_w * scale), round(ctx_h * scale)), Image.LANCZOS)
        if scale < 1.0
        else context
    )

    scratch.mkdir(parents=True, exist_ok=True)
    edit_path = scratch / "edit_src.png"
    small.save(edit_path, "PNG")
    try:
        ref = comfy.upload_image(edit_path)
    except Exception as exc:
        log(f"ERROR edit: upload failed ({exc})")
        return img

    graph = json.loads(TILE_TEMPLATE.read_text())
    graph["clip_encode"]["inputs"]["text"] = edit_prompt
    graph["load"]["inputs"]["image"] = ref
    graph["sampler"]["inputs"]["seed"] = seed
    graph["sampler"]["inputs"]["steps"] = steps
    graph["sampler"]["inputs"]["denoise"] = edit_denoise
    png = comfy.run(graph, "save", tries=120)
    if png is None:
        log("ERROR edit: generation failed")
        return img

    edited = Image.open(io.BytesIO(png)).convert("RGB")
    if edited.size != (ctx_w, ctx_h):
        edited = edited.resize((ctx_w, ctx_h), Image.LANCZOS)
        edited = refine_pass(
            edited, tile_prompt, seed, steps, bt.DENOISE_HI,
            tile, overlap, scratch, "edit refine",
        )

    # Feather the context margin so the patch has no hard boundary.
    out = img.copy()
    fade_x = max(1, min(margin_x, (cx1 - cx0) // 4))
    fade_y = max(1, min(margin_y, (cy1 - cy0) // 4))
    mask_arr = np.outer(
        bt.edge_ramp(ctx_h, fade_y if cy0 > 0 else 0, fade_y if cy1 < img.size[1] else 0),
        bt.edge_ramp(ctx_w, fade_x if cx0 > 0 else 0, fade_x if cx1 < img.size[0] else 0),
    )
    mask = Image.fromarray((mask_arr * 255).astype(np.uint8), mode="L")
    out.paste(edited, (cx0, cy0), mask)
    return out
```

- [ ] **Step 2: Add the CLI flags**

In `build_parser`:

```python
    p.add_argument("--edit", default=None, help="path to an existing image to edit")
    p.add_argument("--region", default=None, help="cell (C2), span (C2-D3), or x,y,w,h")
    p.add_argument("--edit-prompt", default=None)
    p.add_argument("--edit-denoise", type=float, default=0.6)
```

- [ ] **Step 3: Branch into edit mode at the top of `main`**

Insert immediately after `seed` is chosen:

```python
    if args.edit:
        if not args.region or not args.edit_prompt:
            log("ERROR: --edit needs both --region and --edit-prompt")
            return 0
        src = Path(args.edit)
        if not src.exists():
            log(f"ERROR: {src} not found")
            return 0
        img = Image.open(src).convert("RGB")
        region = bgc.parse_region(args.region, img.size[0], img.size[1],
                                 args.tile, args.overlap)
        if not comfy.wait_for_idle():
            log("ERROR: queue never went idle")
            return 0
        scratch = ROOT / "output" / "Backgrounds" / ".scratch"
        out = edit_region(
            img, region, args.edit_prompt, seed, args.steps, args.edit_denoise,
            args.tile_prompt, args.tile, args.overlap, scratch,
        )
        path = save_output(out, Path(args.out), seed, args.png)
        log(f"OK (edit {args.region}) {path}")
        return 0
```

- [ ] **Step 4: Verify against a real image**

```bash
cd /Users/nterlace/Apps/ComfyUI
LATEST=$(ls -t output/Backgrounds/manual/bg_*.jpg | head -1)
echo "editing $LATEST"
venv/bin/python scripts/bg_generate.py \
  --edit "$LATEST" --region C2-D3 \
  --edit-prompt "a huge burning capital ship breaking apart, debris scattering, no text" \
  --seed 555
```

Expected: an output the same size as the input, with cells C2 through D3 replaced and no hard boundary at the patch edge. Compare against the `_grid.jpg` contact sheet to confirm the right area changed.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/bg_generate.py
git add scripts/bg_generate.py
git commit -m "feat: regional editing via contact-sheet addressing"
```

---

### Task 12: Scheduling, retention and job registration

**Files:**
- Create: `launchd/com.binaryveritas.background.plist`
- Modify: `launchd/com.binaryveritas.demotivator.plist`
- Modify: `launchd/newsyslog-jobs.conf`
- Modify: `scripts/jobctl.sh`
- Modify: `scripts/bg_generate.py`

**Interfaces:**
- Consumes: `save_output` (Task 6).
- Produces: `prune(out_dir: Path, keep: int = 30) -> int` — returns the number deleted.

- [ ] **Step 1: Add retention to the driver**

```python
def prune(out_dir: Path, keep: int = 30) -> int:
    """Delete all but the newest `keep` renders in `out_dir`.

    Only ever called on the nightly directory. The manual directory is never
    pruned, so cleanup cannot remove something deliberately made.
    """
    if not out_dir.exists():
        return 0
    files = sorted(
        (p for p in out_dir.glob("bg_*") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for path in files[keep:]:
        path.unlink()
        removed += 1
    return removed
```

Add the flag in `build_parser`:

```python
    p.add_argument("--prune", type=int, default=0,
                   help="keep only the newest N outputs in --out (0 = never prune)")
```

and at the end of `main`, before the final `return 0`:

```python
    if args.prune:
        gone = prune(Path(args.out), args.prune)
        if gone:
            log(f"pruned {gone} old renders from {args.out}")
```

- [ ] **Step 2: Create the nightly plist**

Note there is deliberately no `RunAtLoad` key — matching `com.binaryveritas.demotivator.plist`, so reloading the job or logging in does not kick off a 75-minute render.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.binaryveritas.background</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/nterlace/Apps/ComfyUI/venv/bin/python</string>
        <string>/Users/nterlace/Apps/ComfyUI/scripts/bg_generate.py</string>
        <string>--out</string>
        <string>/Users/nterlace/Apps/ComfyUI/output/Backgrounds/nightly</string>
        <string>--prune</string>
        <string>30</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/nterlace/Apps/ComfyUI</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>HOME</key>
        <string>/Users/nterlace</string>
    </dict>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>21</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/background.launchd.out.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/background.launchd.err.log</string>
</dict>
</plist>
```

- [ ] **Step 3: Pause the demotivator from 8pm to 1am**

In `launchd/com.binaryveritas.demotivator.plist`, replace the `StartCalendarInterval` dict with an array covering hours 1 through 19 only. Declarative hours are used rather than scripting `bootout`/`bootstrap` around each run: there is no restore step that can fail and leave the job down.

```xml
    <key>StartCalendarInterval</key>
    <array>
        <dict><key>Hour</key><integer>1</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>2</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>4</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>5</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>9</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>11</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>13</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>14</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>15</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>16</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>17</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>19</integer><key>Minute</key><integer>30</integer></dict>
    </array>
```

- [ ] **Step 4: Validate both plists before loading anything**

```bash
cd /Users/nterlace/Apps/ComfyUI
plutil -lint launchd/com.binaryveritas.background.plist
plutil -lint launchd/com.binaryveritas.demotivator.plist
venv/bin/python -c "
import plistlib
d = plistlib.load(open('launchd/com.binaryveritas.demotivator.plist','rb'))
hours = sorted(e['Hour'] for e in d['StartCalendarInterval'])
print('demotivator hours:', hours)
assert hours == list(range(1, 20)), hours
assert 'RunAtLoad' not in plistlib.load(
    open('launchd/com.binaryveritas.background.plist','rb'))
print('OK')
"
```

Expected: both lint as OK, hours are 1..19, and the background job has no `RunAtLoad`.

- [ ] **Step 5: Add log rotation**

Append to `launchd/newsyslog-jobs.conf`, matching the existing column alignment:

```
/Users/nterlace/Apps/ComfyUI/logs/background.log                 nterlace:staff     640  5     1024  *    GN
/Users/nterlace/Apps/ComfyUI/logs/background.launchd.out.log     nterlace:staff     640  5     1024  *    GN
/Users/nterlace/Apps/ComfyUI/logs/background.launchd.err.log     nterlace:staff     640  5     1024  *    GN
```

- [ ] **Step 6: Register the job in jobctl**

In `scripts/jobctl.sh`, add to the `JOBS` array after `com.binaryveritas.demotivator`:

```bash
  com.binaryveritas.background
```

and add a case to `logs_for()`:

```bash
    com.binaryveritas.background)
      echo "${COMFY_DIR}/logs/background.log ${COMFY_DIR}/logs/background.launchd.out.log ${COMFY_DIR}/logs/background.launchd.err.log" ;;
```

- [ ] **Step 7: Verify jobctl resolves the new name**

```bash
cd /Users/nterlace/Apps/ComfyUI
bash -n scripts/jobctl.sh && echo "syntax OK"
./scripts/jobctl.sh list
```

Expected: syntax OK, and `com.binaryveritas.background` appears in the table (not loaded yet).

- [ ] **Step 8: Test retention without touching real output**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "
import tempfile, pathlib, time, sys
sys.path.insert(0, '.')
from scripts.bg_generate import prune
d = pathlib.Path(tempfile.mkdtemp())
for i in range(35):
    p = d / f'bg_2026{i:04d}.jpg'; p.write_bytes(b'x'); time.sleep(0.01)
print('deleted', prune(d, keep=30))
print('remaining', len(list(d.glob('bg_*'))))
assert len(list(d.glob('bg_*'))) == 30
print('OK')
"
```

Expected: `deleted 5`, `remaining 30`, `OK`.

- [ ] **Step 9: Load the jobs**

```bash
cd /Users/nterlace/Apps/ComfyUI
cp launchd/com.binaryveritas.background.plist ~/Library/LaunchAgents/
cp launchd/com.binaryveritas.demotivator.plist ~/Library/LaunchAgents/
./scripts/jobctl.sh reload demotivator
./scripts/jobctl.sh start background
./scripts/jobctl.sh list
```

Expected: both loaded, neither running.

- [ ] **Step 10: Full test suite and lint**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/ -v
ruff check .
```

Expected: all tests pass, `All checks passed!`

- [ ] **Step 11: Commit**

```bash
git add launchd/com.binaryveritas.background.plist \
        launchd/com.binaryveritas.demotivator.plist \
        launchd/newsyslog-jobs.conf scripts/jobctl.sh scripts/bg_generate.py
git commit -m "feat: 9pm nightly background job with retention and demotivator pause"
```

---

## Self-Review

**1. Spec coverage.** Every spec section maps to a task:

| Spec section | Task |
|---|---|
| Target 7680x2880, base 1920x720 | 1, 6 |
| Stage 1, prompt resolution + pool + fallback | 9 |
| Stage 2, base render | 1, 6 |
| Stage 3, ESRGAN 4x with two SaveImage nodes | 1 |
| Stage 4, progressive refinement | 7, 8 |
| Tile prompt constant | 6 (constant), 7 (applied) |
| Luma-gated denoise | 4 (function), 7 (applied) |
| Per-tile drift correction | 4 (function), 7 (applied) |
| Stage 5, save, JPEG q95 / `--png` | 6 |
| Tile grid, even distribution | 2 |
| Blending | 3 |
| Regional editing | 10 (addressing), 11 (mechanism) |
| CLI | 6, 11, 12 |
| Scheduling, queue discipline, demotivator pause | 5 (`wait_for_idle`), 12 |
| Retention | 12 |
| Error handling, exit 0, tile-failure degradation | 6, 7 |
| Testing | 2, 3, 4, 9, 10 |

Two deliberate deviations from the spec, both noted where they occur: the HTTP layer is split into `bg_comfy.py` rather than living in the driver, and `--prune` is exposed as a flag so the nightly plist can request retention while manual runs never prune.

**2. Placeholder scan.** No TBD, TODO, "handle edge cases", or "similar to Task N". Every code step carries the actual code; every verification step carries the actual command and its expected output.

**3. Type consistency.** Checked across tasks — `tile_origins`, `tile_grid`, `edge_fades`, `edge_ramp`, `tile_weight`, `Accumulator.add/result`, `match_stats`, `mean_luma`, `denoise_for_luma`, `DENOISE_HI`, `TILE`, `OVERLAP`, `submit`, `poll`, `upload_image`, `fetch_image`, `wait_for_idle`, `run`, `render_base`, `refine_tile`, `refine_pass`, `progressive`, `edit_region`, `save_output`, `prune`, `scene_prompt`, `SUBJECT_POOL`, `FALLBACK`, `cell_label`, `parse_region`, `contact_sheet` are each defined once and referenced under the same name and signature everywhere else.

One consistency note worth stating: Task 3's `edge_ramp` is reused by Task 11 to build the edit-patch feather mask. That is intentional reuse, not duplication — the same ramp shape that makes tile seams invisible makes patch boundaries invisible.
