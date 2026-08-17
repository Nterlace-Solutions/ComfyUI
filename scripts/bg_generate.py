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
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("background")

BASE_TEMPLATE = ROOT / "workflows" / "background" / "bg_base_api.json"
TILE_TEMPLATE = ROOT / "workflows" / "background" / "bg_tile_i2i_api.json"
LOGFILE = ROOT / "logs" / "background.log"

# The display wall: six 2560x1440 monitors, three wide by two tall.
TARGET_W = 7680
TARGET_H = 2880
BASE_W = CFG.get("base_width", 1920)
BASE_H = CFG.get("base_height", 720)

# Deliberately carries no compositional content. Refining a tile with the full
# scene prompt is the standard failure mode of this technique — a tile holding
# only empty sky, told "space battle", hallucinates a warship into it.
TILE_PROMPT = CFG.get("tile_prompt", "sharp focus, fine natural texture, crisp detail, high quality")

# Poll ceiling per tile, in 5s intervals. A tile itself takes ~95s, but it can
# sit behind another job's render: an observed demotivator collision held the
# queue for 23 minutes. A 600s ceiling threw away two tiles that the server had
# very likely already finished, so this is set far above the happy path. It only
# costs anything when something is already wrong.
TILE_POLL_TRIES = CFG.get("tile_poll_tries", 480)  # 40 minutes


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

    png = comfy.run(graph, "save", tries=TILE_POLL_TRIES)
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
    even denoise 0.35 rewrote buildings inconsistently between tiles.

    So the edit runs as a SINGLE low-resolution pass, which is internally
    coherent by construction, and detail is then restored by the ordinary
    tiled refine at denoise 0.25.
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
    png = comfy.run(graph, "save", tries=TILE_POLL_TRIES)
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

    # Feather the context margin so the patch has no hard boundary. Reuses the
    # same ramp that makes tile seams invisible.
    fade_x = max(1, min(margin_x, ctx_w // 4))
    fade_y = max(1, min(margin_y, ctx_h // 4))
    mask_arr = np.outer(
        bt.edge_ramp(ctx_h, fade_y if cy0 > 0 else 0, fade_y if cy1 < img.size[1] else 0),
        bt.edge_ramp(ctx_w, fade_x if cx0 > 0 else 0, fade_x if cx1 < img.size[0] else 0),
    )
    mask = Image.fromarray((mask_arr * 255).astype(np.uint8), mode="L")
    out = img.copy()
    out.paste(edited, (cx0, cy0), mask)
    return out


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
    p.add_argument("--steps", type=int, default=CFG.get("steps", 8))
    p.add_argument("--denoise", type=float, default=CFG.get("denoise", bt.DENOISE_HI))
    p.add_argument("--tile", type=int, default=CFG.get("tile", bt.TILE))
    p.add_argument("--overlap", type=int, default=CFG.get("overlap", bt.OVERLAP))
    p.add_argument("--width", type=int, default=BASE_W)
    p.add_argument("--height", type=int, default=BASE_H)
    p.add_argument("--tile-prompt", default=TILE_PROMPT)
    p.add_argument("--no-refine", action="store_true")
    p.add_argument("--single-pass", action="store_true")
    p.add_argument("--png", action="store_true")
    p.add_argument("--keep-intermediates", action="store_true")
    p.add_argument("--out", default=str(ROOT / "output" / "Backgrounds" / "manual"))
    # Not sourced from CFG: the launchd agent's plist passes --prune 30
    # explicitly, so this default can never win on a scheduled run and the
    # panel does not expose a "prune" config knob (see jobs/background/schema.json).
    # This default only governs manual, no-flag invocations from a terminal.
    p.add_argument("--prune", type=int, default=0,
                   help="keep only the newest N outputs in --out (0 = never prune)")
    p.add_argument("--edit", default=None, help="path to an existing image to edit")
    p.add_argument("--region", default=None,
                   help="cell (C2), span (C2-D3), or raw x,y,w,h")
    p.add_argument("--edit-prompt", default=None)
    p.add_argument("--edit-denoise", type=float, default=0.6)
    return p


def prune(out_dir: Path, keep: int = 30) -> int:
    """Delete all but the newest `keep` renders in `out_dir`.

    Only ever called on the nightly directory. The manual directory is never
    pruned, so cleanup cannot remove something deliberately made.
    """
    if not out_dir.exists():
        return 0
    # Count only real renders. The "_grid" contact sheets also start with bg_,
    # so counting them would silently halve the retention window; each sheet is
    # deleted alongside the render it belongs to instead.
    renders = sorted(
        (p for p in out_dir.glob("bg_*") if p.is_file() and not p.stem.endswith("_grid")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = 0
    for path in renders[keep:]:
        sheet = path.with_name(path.stem + "_grid.jpg")
        path.unlink()
        removed += 1
        if sheet.exists():
            sheet.unlink()
    return removed


def main() -> int:
    args = build_parser().parse_args()
    seed = args.seed if args.seed is not None else random.randint(0, 2**31 - 1)
    if args.edit:
        if not args.region or not args.edit_prompt:
            log("ERROR: --edit needs both --region and --edit-prompt")
            return 0
        src = Path(args.edit)
        if not src.exists():
            log(f"ERROR: {src} not found")
            return 0
        img = Image.open(src).convert("RGB")
        try:
            region = bgc.parse_region(
                args.region, img.size[0], img.size[1], args.tile, args.overlap
            )
        except ValueError as exc:
            log(f"ERROR: {exc}")
            return 0
        log(f"START edit {src.name} region={args.region} seed={seed}")
        if not comfy.wait_for_idle(notify=log):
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

    if args.prompt:
        prompt = args.prompt
    else:
        prompt = bgp.scene_prompt(seed)
        log(f"gemma prompt: {prompt!r}")

    log(f"START seed={seed} prompt={prompt!r}")
    if not comfy.wait_for_idle(notify=log):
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

    if args.prune:
        gone = prune(Path(args.out), args.prune)
        if gone:
            log(f"pruned {gone} old renders from {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
