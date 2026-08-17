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

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import scripts.bg_comfy as comfy  # noqa: E402
import scripts.bg_contact as bgc  # noqa: E402
import scripts.bg_prompt as bgp  # noqa: E402
import scripts.bg_tiles as bt  # noqa: E402

BASE_TEMPLATE = ROOT / "workflows" / "background" / "bg_base_api.json"
TILE_TEMPLATE = ROOT / "workflows" / "background" / "bg_tile_i2i_api.json"
LOGFILE = ROOT / "logs" / "background.log"

# The display wall: six 2560x1440 monitors, three wide by two tall.
TARGET_W = 7680
TARGET_H = 2880
BASE_W = 1920
BASE_H = 720

# Deliberately carries no compositional content. Refining a tile with the full
# scene prompt is the standard failure mode of this technique — a tile holding
# only empty sky, told "space battle", hallucinates a warship into it.
TILE_PROMPT = "sharp focus, fine natural texture, crisp detail, high quality"


def log(msg: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(line)  # noqa: T201 - launchd captures stdout into background.launchd.out.log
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
            refined = refine_tile(crop, prompt, seed, steps, denoise, scratch, index)
            arr = np.asarray(refined, dtype=np.uint8)
            weight = bt.tile_weight(fx[i], fy[j], arr.shape[1], arr.shape[0])
            acc.add(x, y, arr, weight)
            log(f"{label}: tile {index}/{total} done")
    return Image.fromarray(acc.result())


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

    A single 4x jump means all structure originates in the 1.38 MP base — a
    futuristic city gets bigger buildings, never more of them. Refining at an
    intermediate scale adds structure the second upscale carries forward.

    The mid-scale image comes from downscaling the 4x ESRGAN result rather than
    running ESRGAN a second time: a second 4x pass on a 3840x1440 image would
    produce a 14592x7296 intermediate (106 MP, 1.3 GB as float32) for no
    benefit, since the refine pass supplies the detail anyway.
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


def save_output(img: Image.Image, out_dir: Path, seed: int, as_png: bool) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    ext = "png" if as_png else "jpg"
    path = out_dir / f"bg_{stamp}_{seed}.{ext}"
    if as_png:
        img.save(path, "PNG")
    else:
        img.save(path, "JPEG", quality=95, subsampling=0)
    bgc.contact_sheet(img, path.with_name(path.stem + "_grid.jpg"))
    return path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("prompt", nargs="?", default=None)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--steps", type=int, default=8)
    p.add_argument("--denoise", type=float, default=bt.DENOISE_HI)
    p.add_argument("--tile", type=int, default=bt.TILE)
    p.add_argument("--overlap", type=int, default=bt.OVERLAP)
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
    if args.prompt:
        prompt = args.prompt
    else:
        prompt = bgp.scene_prompt(seed)
        log(f"gemma prompt: {prompt!r}")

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

    if args.keep_intermediates:
        pre = save_output(img, Path(args.out), seed, args.png)
        log(f"kept pre-refine image {pre}")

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


if __name__ == "__main__":
    sys.exit(main())
