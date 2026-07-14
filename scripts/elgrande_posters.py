#!/usr/bin/env python3
"""El Grande Artisto — memorial poster generator.

For each of the father's paintings in the archive, this driver:

  1. Extracts the painting's colour palette.
  2. Has the local gemma model design a soft, out-of-focus ambient BACKGROUND
     that echoes that painting's palette and mood (Ideogram 4, textless).
  3. Renders the background (832-wide portrait poster) via ComfyUI, re-rolling
     past Ideogram's false-positive safety cards.
  4. Composites the painting as a framed print (ivory matte + gold keyline +
     soft shadow) centred in the upper portion of the poster.
  5. Aligns an inspirational quote + author in the lower negative space,
     with the painting's title as a caption and the site URL at the foot.
  6. Saves the finished poster NAMED AFTER THE PAINTING to
     elgrandeartisto/public/generated/posters/<Painting_Name>.png

Resumable: already-rendered posters are skipped. Runs one painting at a time
so it is safe to background overnight (each MPS render is ~8-12 min).

Usage:
  python scripts/elgrande_posters.py --list            # show the plan, render nothing
  python scripts/elgrande_posters.py --only "Autumn"   # render just matching paintings
  python scripts/elgrande_posters.py                   # render all (skips done)
  python scripts/elgrande_posters.py --force           # re-render even if done
"""
import argparse
import copy
import hashlib
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.bv_quotes import QUOTES  # noqa: E402
from scripts.bv_blockcheck import is_blocked  # noqa: E402
from scripts.bv_text import (  # noqa: E402
    QUOTE_SCRIPT_FONTS, _choose_script_path, _load_font,
    _draw_tracked, _tracked_width, _wrap_tracked,
)

SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "binary_veritas_api.json"
ARCHIVE = Path("/Users/nterlace/Apps/elgrandeartisto/elgrandeartisto_archive")
OUT_DIR = Path("/Users/nterlace/Apps/elgrandeartisto/public/generated/posters")
RENDER_DIR = ROOT / "output" / "ElGrande"     # raw ComfyUI backgrounds land here
LOGFILE = ROOT / "logs" / "elgrande_posters.log"
GEMMA = "gemma4_e4b_it_fp8_scaled.safetensors"
MAX_ATTEMPTS = 4

# Poster canvas (portrait 2:3-ish; matches the proven Ideogram MPS render size).
CANVAS_W, CANVAS_H = 832, 1472

# Files in the archive that are NOT paintings (textures / assets).
NON_PAINTINGS = {"dark_wood_texture"}

# ─── Palette ────────────────────────────────────────────────────────────────

GOLD = (214, 178, 102, 255)
IVORY = (247, 243, 234)
DARK_INK = (34, 30, 26)


def dominant_palette(path: Path, n: int = 6):
    """Return up to n dominant colours as #RRGGBB, most-common first."""
    im = Image.open(path).convert("RGB").resize((120, 120))
    q = im.quantize(colors=n, method=Image.FASTOCTREE)
    pal = q.getpalette()
    counts = sorted(q.getcolors(), key=lambda c: -c[0])
    hexes = []
    for _, idx in counts:
        r, g, b = pal[idx * 3: idx * 3 + 3]
        hexes.append(f"#{r:02x}{g:02x}{b:02x}")
    return hexes


# ─── Painting discovery + de-duplication ─────────────────────────────────────

_DATE_TOKENS = re.compile(
    r"\s*(?:-\s*)?(?:\d{1,2}-\d{1,2}(?:-\d{2,4})?|\d{2}-\d{4}|v\d+|ver\s*\d+)\s*$",
    re.IGNORECASE,
)


def clean_title(stem: str) -> str:
    """Human-readable painting title from a filename stem."""
    t = stem.replace("_", " ").strip()
    t = re.sub(r"\s*-\s*1st Painting$", "", t, flags=re.IGNORECASE)
    # strip trailing date/version tokens, possibly repeated
    prev = None
    while prev != t:
        prev = t
        t = _DATE_TOKENS.sub("", t).strip()
    t = re.sub(r"\s+", " ", t)
    return t


def safe_name(title: str) -> str:
    """Web-safe output filename base (no extension)."""
    return re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def discover_paintings():
    """Return a de-duplicated list of (path, title, out_name) for real paintings.

    De-dup is two-pass: first drop byte-identical files (md5), then collapse
    files that clean to the same title (near-dup rescans) keeping the largest.
    """
    files = [p for p in sorted(ARCHIVE.iterdir())
             if p.suffix.lower() in (".jpg", ".jpeg", ".png")
             and p.stem not in NON_PAINTINGS]

    # pass 1: byte-identical — prefer the human-spaced filename
    by_md5 = {}
    for p in files:
        h = _md5(p)
        keep = by_md5.get(h)
        if keep is None or (" " in p.name and " " not in keep.name):
            by_md5[h] = p
    files = list(by_md5.values())

    # pass 2: same cleaned title — keep the largest file (best resolution)
    by_title = {}
    for p in files:
        title = clean_title(p.stem)
        keep = by_title.get(title)
        if keep is None or p.stat().st_size > keep.stat().st_size:
            by_title[title] = p

    out = []
    for title, p in by_title.items():
        out.append((p, title, safe_name(title)))
    out.sort(key=lambda t: t[1].lower())
    return out


# ─── ComfyUI plumbing (mirrors binary_veritas_generate.py) ───────────────────

def log(msg: str) -> None:
    line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    LOGFILE.parent.mkdir(exist_ok=True)
    with open(LOGFILE, "a") as f:
        f.write(line + "\n")


def server_up() -> bool:
    try:
        urllib.request.urlopen(f"{SERVER}/", timeout=5)
        return True
    except Exception:
        return False


def submit(graph: dict) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(
        f"{SERVER}/prompt", data=body, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))["prompt_id"]


def poll(pid: str, tries: int, interval: int):
    for _ in range(tries):
        time.sleep(interval)
        h = json.load(urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=30))
        if pid in h:
            st = h[pid]["status"]
            if st.get("completed"):
                return h[pid]["outputs"]
            if st.get("status_str") == "error":
                return None
    return None


SCENE_INSTRUCTION = (
    "You design soft ambient BACKGROUNDS for memorial art posters. A framed "
    "painting will be placed on top of your background, so it must be quiet and "
    "un-distracting — an atmospheric wash, NOT a competing scene.\n\n"
    "This background accompanies a painting titled \"{title}\". Echo its palette: "
    "{palette}. Design a gentle, out-of-focus, painterly backdrop in those colours "
    "— soft gradients, hazy light, blurred organic texture or faint bokeh, deep "
    "calm negative space. Keep it dim and understated so a framed picture reads "
    "clearly against it.\n\n"
    "CRITICAL — NO text, words, letters, numbers, signage, logos, or typography of "
    "any kind. NO sharp foreground objects, NO people or faces. It is a pure, "
    "wordless, soft abstract wash.\n"
    "Avoid violent/destructive words (explode, shatter, break, pierce, blood, die). "
    "Keep every field short and concrete.\n\n"
    "Output ONLY one minified JSON object — no markdown, no commentary — with keys:\n"
    '{{"high_level_description": "<one sentence>", '
    '"style_description": {{"aesthetics": "<short>", "lighting": "<short>", '
    '"medium": "<short>", "art_style": "<short>"}}, '
    '"compositional_deconstruction": {{"background": "<short>", "elements": []}}}}'
)


def fallback_scene(title: str, palette):
    return {
        "high_level_description": f"A soft, hazy colour wash echoing the palette of {title}.",
        "style_description": {
            "aesthetics": "quiet, atmospheric, painterly",
            "lighting": "soft diffuse light",
            "medium": "abstract painting",
            "art_style": "impressionistic blur",
        },
        "compositional_deconstruction": {
            "background": "a gentle out-of-focus gradient of " + ", ".join(palette[:3])
            + " with deep calm negative space",
            "elements": [],
        },
    }


def gen_scene(title: str, palette, seed: int):
    instr = SCENE_INSTRUCTION.format(title=title, palette=", ".join(palette))
    g = {
        "clip": {"class_type": "CLIPLoader",
                 "inputs": {"clip_name": GEMMA, "type": "ideogram4", "device": "default"}},
        "gen": {"class_type": "TextGenerate", "inputs": {
            "clip": ["clip", 0], "prompt": instr, "max_length": 512,
            "sampling_mode": "on", "sampling_mode.temperature": 1.0,
            "sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95,
            "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.05,
            "sampling_mode.seed": seed, "thinking": False, "use_default_template": True}},
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }
    try:
        pid = submit(g)
    except Exception as e:
        log(f"WARN scene-gen submit failed ({e}); using fallback")
        return None
    outs = poll(pid, tries=96, interval=5)
    if not outs:
        return None
    txt = (outs.get("out", {}).get("text") or [""])[0]
    try:
        scene = json.loads(txt)
        if isinstance(scene, dict) and "compositional_deconstruction" in scene:
            scene.setdefault("compositional_deconstruction", {})["elements"] = []
            return scene
    except Exception:
        pass
    return None


def render_background(title: str, palette):
    """Render one textless background poster. Return Path or None."""
    scene = gen_scene(title, palette, random.randint(0, 2**31 - 1)) \
        or fallback_scene(title, palette)
    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    graph["clip_encode"]["inputs"]["text"] = json.dumps(scene, ensure_ascii=False)
    graph["noise"]["inputs"]["noise_seed"] = random.randint(0, 2**63 - 1)
    graph["latent"]["inputs"]["width"] = CANVAS_W
    graph["latent"]["inputs"]["height"] = CANVAS_H
    graph["scheduler"]["inputs"]["steps"] = 20   # soft blurred bg — 20 is plenty, ~30% faster
    graph["save"]["inputs"]["filename_prefix"] = "ElGrande/EG"
    try:
        pid = submit(graph)
    except urllib.error.HTTPError as e:
        log(f"ERROR /prompt HTTP {e.code}: {e.read().decode()[:300]}")
        return None
    except Exception as e:
        log(f"ERROR /prompt failed: {e}")
        return None
    outs = poll(pid, tries=300, interval=10)
    if not outs:
        log(f"ERROR render {pid} did not complete")
        return None
    imgs = outs.get("save", {}).get("images", [])
    if not imgs:
        return None
    return RENDER_DIR / imgs[0]["filename"]


# ─── Composition ─────────────────────────────────────────────────────────────

def _fit(size, box_w, box_h):
    """Scale (w,h) to fit inside box preserving aspect."""
    w, h = size
    s = min(box_w / w, box_h / h)
    return max(1, int(w * s)), max(1, int(h * s))


def _cover(im: Image.Image, w: int, h: int) -> Image.Image:
    """Scale to COVER (w,h) preserving aspect, then centre-crop."""
    s = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    x = (im.width - w) // 2
    y = (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def derive_backdrop(painting_path: Path) -> Image.Image:
    """Backdrop derived from the painting itself: a blurred, dimmed, softly
    desaturated full-bleed zoom. Guaranteed palette/mood match, no GPU, no
    safety filter — this is what 'background similar to each photo' asks for."""
    from PIL import ImageEnhance
    bg = Image.open(painting_path).convert("RGB")
    bg = _cover(bg, CANVAS_W, CANVAS_H)
    bg = bg.filter(ImageFilter.GaussianBlur(CANVAS_W * 0.055))
    bg = ImageEnhance.Color(bg).enhance(0.82)        # gently desaturate
    bg = ImageEnhance.Brightness(bg).enhance(0.55)   # dim so the print pops
    return bg.convert("RGBA")


def compose_poster(bg_img: Image.Image, painting_path: Path, title: str,
                   quote: str, source: str, out_path: Path):
    """Frame the painting on the background, add quote + title + URL, save PNG."""
    poster = bg_img.convert("RGBA")
    W, H = poster.size
    draw = ImageDraw.Draw(poster)

    # --- gentle vignette so the framed print pops off the wash ---
    vg = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vg)
    vd.ellipse([-int(W * 0.25), -int(H * 0.15), int(W * 1.25), int(H * 1.05)], fill=90)
    vg = vg.filter(ImageFilter.GaussianBlur(W * 0.12))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    poster = Image.composite(poster, Image.alpha_composite(poster, dark),
                             vg.point(lambda a: 255 - a))
    draw = ImageDraw.Draw(poster)

    # --- painting, matted + gold keyline, in the upper portion ---
    painting = Image.open(painting_path).convert("RGB")
    pw, ph = _fit(painting.size, int(W * 0.74), int(H * 0.46))
    painting = painting.resize((pw, ph), Image.LANCZOS)

    matte = int(W * 0.030)
    key = max(2, int(W * 0.004))
    fw, fh = pw + 2 * matte, ph + 2 * matte           # framed size (incl. matte)
    frame = Image.new("RGBA", (fw, fh), IVORY + (255,))
    fd = ImageDraw.Draw(frame)
    fd.rectangle([matte - key, matte - key, matte + pw + key - 1, matte + ph + key - 1],
                 outline=GOLD, width=key)
    frame.paste(painting, (matte, matte))

    fx = (W - fw) // 2
    fy = int(H * 0.085)

    # soft drop shadow
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    pad = int(W * 0.02)
    sd.rectangle([fx - pad, fy - pad + int(H * 0.012),
                  fx + fw + pad, fy + fh + pad + int(H * 0.012)],
                 fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(W * 0.02))
    poster = Image.alpha_composite(poster, shadow)
    poster.alpha_composite(frame, (fx, fy))
    draw = ImageDraw.Draw(poster)

    text_top = fy + fh + int(H * 0.045)               # everything below the frame

    # --- painting title caption (elegant serif, gold) ---
    title_font = _load_font(
        [("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
         ("/System/Library/Fonts/Supplemental/Baskerville.ttc", "Baskerville")],
        int(W * 0.040))
    tw = _tracked_width(draw, title, title_font, 3)
    _draw_tracked(draw, ((W - tw) // 2 + 1, text_top + 1), title, title_font,
                  (0, 0, 0, 150), 3)
    _draw_tracked(draw, ((W - tw) // 2, text_top), title, title_font, GOLD, 3)

    # thin gold rule under the title
    rule_y = text_top + int(W * 0.058)
    rw = int(W * 0.16)
    draw.line([(W // 2 - rw, rule_y), (W // 2 + rw, rule_y)], fill=GOLD, width=2)

    # --- quote (elegant cursive script) + author in the lower negative space ---
    qpath = _choose_script_path(QUOTE_SCRIPT_FONTS)

    def qfont(sz):
        if qpath:
            try:
                return ImageFont.truetype(qpath, sz)
            except Exception:
                pass
        return _load_font(QUOTE_SCRIPT_FONTS, sz)

    qsize = int(W * 0.066)
    qfnt = qfont(qsize)
    margin_x = int(W * 0.11)
    max_w = W - 2 * margin_x
    tracking = 1
    lines = _wrap_tracked(draw, quote, qfnt, max_w, tracking)
    while len(lines) > 4 and qsize > 18:
        qsize -= 2
        qfnt = qfont(qsize)
        lines = _wrap_tracked(draw, quote, qfnt, max_w, tracking)
    line_h = int(qsize * 1.42)

    author_font = _load_font(
        [("/System/Library/Fonts/Supplemental/Cochin.ttc", "Cochin"),
         ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next")],
        int(W * 0.030))
    author_text = f"— {source} —"

    quote_block_h = len(lines) * line_h
    gap = int(H * 0.028)
    total_h = quote_block_h + gap + int(W * 0.030)

    # vertically centre the quote block in the space between title-rule and URL
    zone_top = rule_y + int(H * 0.045)
    zone_bottom = H - int(H * 0.085)
    qy = zone_top + max(0, (zone_bottom - zone_top - total_h) // 2)

    for i, line in enumerate(lines):
        lw = _tracked_width(draw, line, qfnt, tracking)
        lx = (W - lw) // 2
        ly = qy + i * line_h
        _draw_tracked(draw, (lx + 2, ly + 2), line, qfnt, (0, 0, 0, 170), tracking)
        _draw_tracked(draw, (lx, ly), line, qfnt, (247, 243, 234, 255), tracking)

    aw = _tracked_width(draw, author_text, author_font, 3)
    ay = qy + quote_block_h + gap
    _draw_tracked(draw, ((W - aw) // 2 + 1, ay + 1), author_text, author_font,
                  (0, 0, 0, 150), 3)
    _draw_tracked(draw, ((W - aw) // 2, ay), author_text, author_font, GOLD, 3)

    # --- site URL at the foot ---
    url_font = _load_font(
        [("/System/Library/Fonts/Supplemental/Futura.ttc", "Futura"),
         ("/System/Library/Fonts/Avenir Next.ttc", "Avenir Next")],
        int(W * 0.024))
    url = "elgrandeartisto.com"
    uw = _tracked_width(draw, url, url_font, 4)
    uy = H - int(H * 0.055)
    _draw_tracked(draw, ((W - uw) // 2 + 1, uy + 1), url, url_font, (0, 0, 0, 140), 4)
    _draw_tracked(draw, ((W - uw) // 2, uy), url, url_font, (222, 214, 198, 235), 4)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    poster.convert("RGB").save(out_path, "PNG")
    return True


# ─── Batch driver ────────────────────────────────────────────────────────────

def _ideogram_backdrop(path: Path, title: str, out_name: str):
    """Render + de-block an Ideogram background. Returns PIL image or None."""
    palette = dominant_palette(path)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        bg = render_background(title, palette)
        if bg is None:
            log(f"FAIL {out_name}: no background")
            return None
        if is_blocked(bg):
            log(f"BLOCKED {out_name} bg (attempt {attempt}/{MAX_ATTEMPTS}) — re-rolling")
            try:
                bg.unlink()
            except OSError:
                pass
            continue
        img = Image.open(bg).convert("RGBA")
        try:
            bg.unlink()
        except OSError:
            pass
        return img
    log(f"GAVE UP {out_name} after {MAX_ATTEMPTS} blocked backgrounds")
    return None


def make_poster(path: Path, title: str, out_name: str, force: bool, engine: str):
    out_path = OUT_DIR / f"{out_name}.png"
    if out_path.exists() and not force:
        log(f"SKIP {out_name} (already rendered)")
        return True

    quote, source = random.choice(QUOTES)

    if engine == "ideogram":
        bg_img = _ideogram_backdrop(path, title, out_name)
        if bg_img is None:
            log(f"FALLBACK {out_name}: ideogram blocked, deriving backdrop from painting")
            bg_img = derive_backdrop(path)
    else:
        bg_img = derive_backdrop(path)

    if compose_poster(bg_img, path, title, quote, source, out_path):
        log(f"OK {out_name}.png  title={title!r} quote={quote!r} — {source} [engine={engine}]")
        return True
    log(f"FAIL {out_name}: compose error")
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="show plan, render nothing")
    ap.add_argument("--only", help="substring filter on painting title")
    ap.add_argument("--force", action="store_true", help="re-render even if done")
    ap.add_argument("--engine", choices=["derive", "ideogram"], default="derive",
                    help="backdrop source: 'derive' (blurred painting, fast/reliable) "
                         "or 'ideogram' (AI wash, slow, falls back to derive if blocked)")
    args = ap.parse_args()

    paintings = discover_paintings()
    if args.only:
        needle = args.only.lower()
        paintings = [p for p in paintings if needle in p[1].lower()]

    if args.list:
        print(f"{len(paintings)} distinct paintings -> {OUT_DIR}")
        for path, title, out_name in paintings:
            done = (OUT_DIR / f"{out_name}.png").exists()
            print(f"  [{'x' if done else ' '}] {out_name}.png   <- {path.name}   ({title})")
        return 0

    if args.engine == "ideogram" and not server_up():
        log("SKIP: ComfyUI server not reachable at 127.0.0.1:8188")
        return 1

    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    log(f"START batch: {len(paintings)} paintings [engine={args.engine}]")
    done = 0
    for path, title, out_name in paintings:
        if make_poster(path, title, out_name, args.force, args.engine):
            done += 1
    log(f"DONE: {done}/{len(paintings)} posters in {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
