#!/usr/bin/env python3
"""Build the Binary Veritas live gallery infographic.

Scans output/BinaryVeritas/*.png, reads each image's embedded caption (ComfyUI
stores the prompt graph in the PNG), pulls out the inspirational quote and the
scene description, and writes a self-contained gallery/index.html: an infographic
of the routine plus a newest-first grid. Re-run on every new image (launchd
WatchPaths) so the dashboard is always current.
"""
import html
import json
import urllib.request
from datetime import datetime
from pathlib import Path

from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.bv_blockcheck import is_blocked  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / "output" / "BinaryVeritas"
GALLERY_DIR = ROOT / "gallery"
OUT_HTML = GALLERY_DIR / "index.html"
CACHE = GALLERY_DIR / "captions_cache.json"
SERVER = "http://127.0.0.1:8188"
REFRESH_SECONDS = 90


def load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def caption_from_png(path: Path):
    """Return (quote, scene) extracted from the PNG's embedded prompt, or (None, None)."""
    try:
        info = Image.open(path).info
        graph = json.loads(info.get("prompt", ""))
        text = graph.get("clip_encode", {}).get("inputs", {}).get("text")
        if not isinstance(text, str):
            return None, None
        cap = json.loads(text)
        scene = cap.get("high_level_description", "") or ""
        quote = ""
        for el in cap.get("compositional_deconstruction", {}).get("elements", []):
            if isinstance(el, dict) and el.get("type") == "text" and el.get("text"):
                quote = el["text"]
                break
        return quote, scene
    except Exception:
        return None, None


def collect():
    cache = load_cache()
    pngs = sorted(IMG_DIR.glob("BV_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    items = []
    for p in pngs:
        if is_blocked(p):
            continue  # never display an Ideogram safety-refusal card
        quote, scene = caption_from_png(p)
        if quote or scene:
            cache[p.name] = {"quote": quote, "scene": scene}
        cached = cache.get(p.name, {})
        items.append({
            "filename": p.name,
            "rel": f"../output/BinaryVeritas/{p.name}",
            "when": datetime.fromtimestamp(p.stat().st_mtime).strftime("%b %d, %Y · %H:%M"),
            "quote": cached.get("quote", ""),
            "scene": cached.get("scene", ""),
        })
    GALLERY_DIR.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1))
    return items


def render_cards(items) -> str:
    if not items:
        return ('<div class="empty">No images yet. The first one is rendering '
                '(~20 min) — this page refreshes itself automatically.</div>')
    cards = []
    for it in items:
        quote = html.escape(it["quote"]) if it["quote"] else '<span class="nop">quote not recorded</span>'
        scene = html.escape(it["scene"])
        scene_html = f'<p class="scene">{scene}</p>' if scene else ""
        cards.append(f"""
      <figure class="card">
        <div class="imgwrap"><img loading="lazy" src="{html.escape(it['rel'])}" alt="{html.escape(it['filename'])}"></div>
        <figcaption>
          <p class="quote">{quote}</p>
          {scene_html}
          <p class="meta"><span class="fn">{html.escape(it['filename'])}</span><span class="ts">{html.escape(it['when'])}</span></p>
        </figcaption>
      </figure>""")
    return "\n".join(cards)


def build():
    items = collect()
    updated = datetime.now().strftime("%b %d, %Y · %H:%M:%S")
    page = TEMPLATE
    page = page.replace("{{REFRESH}}", str(REFRESH_SECONDS))
    page = page.replace("{{COUNT}}", str(len(items)))
    page = page.replace("{{UPDATED}}", html.escape(updated))
    page = page.replace("{{CARDS}}", render_cards(items))
    GALLERY_DIR.mkdir(exist_ok=True)
    OUT_HTML.write_text(page)
    print(f"wrote {OUT_HTML} ({len(items)} images)")


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="{{REFRESH}}">
<title>Binary Veritas — Daily Inspiration Engine</title>
<style>
  :root{
    --bg:#070809; --panel:#11130f; --panel2:#171a13; --line:#2a2f22;
    --txt:#f1ede3; --muted:#9a9684; --gold:#e3b341; --sage:#9fc28a; --sky:#7fb8d6;
    --glow:0 0 26px rgba(227,179,65,.18);
  }
  *{box-sizing:border-box}
  body{margin:0;background:
      radial-gradient(1100px 560px at 82% -10%, rgba(227,179,65,.10), transparent 60%),
      radial-gradient(900px 500px at -8% 8%, rgba(127,184,214,.07), transparent 55%),
      var(--bg);
    color:var(--txt);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;}
  .wrap{max-width:1180px;margin:0 auto;padding:38px 22px 80px}
  code{font-family:"SF Mono",ui-monospace,Menlo,monospace}

  header{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:14px}
  .logo{width:46px;height:46px;border-radius:11px;display:grid;place-items:center;
    background:linear-gradient(135deg,var(--gold),var(--sage));color:#1a1402;font-weight:800;
    font-family:Georgia,serif;box-shadow:var(--glow)}
  h1{font-size:23px;margin:0;letter-spacing:.3px}
  .tag{color:var(--muted);font-size:13px;margin-top:3px}
  .live{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);
    border:1px solid var(--line);border-radius:999px;padding:7px 13px;background:var(--panel)}
  .dot{width:8px;height:8px;border-radius:50%;background:var(--sage);animation:pulse 2s infinite}
  @keyframes pulse{0%{box-shadow:0 0 0 0 rgba(159,194,138,.5)}70%{box-shadow:0 0 0 9px rgba(159,194,138,0)}100%{box-shadow:0 0 0 0 rgba(159,194,138,0)}}

  .section-label{text-transform:uppercase;letter-spacing:2.5px;font-size:11px;color:var(--muted);
    margin:42px 0 16px;font-weight:600}

  .pipe{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
  .step{position:relative;background:linear-gradient(180deg,var(--panel2),var(--panel));
    border:1px solid var(--line);border-radius:14px;padding:18px 16px}
  .step .n{font-family:"SF Mono",monospace;font-size:12px;color:var(--gold)}
  .step h3{margin:9px 0 6px;font-size:15px}
  .step p{margin:0;color:var(--muted);font-size:13px}
  .step::after{content:"→";position:absolute;right:-12px;top:50%;transform:translateY(-50%);
    color:var(--line);font-size:18px;z-index:2}
  .pipe .step:last-child::after{content:""}
  .step .ico{font-size:20px}

  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
  .stat{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:16px}
  .stat .v{font-size:22px;font-weight:700}
  .stat .v.gold{color:var(--gold)} .stat .v.sage{color:var(--sage)} .stat .v.sky{color:var(--sky)}
  .stat .k{color:var(--muted);font-size:12px;margin-top:3px;text-transform:uppercase;letter-spacing:1px}
  .note{margin-top:14px;font-size:12.5px;color:var(--muted);border-left:2px solid var(--gold);padding:4px 0 4px 12px}

  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:18px}
  .card{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:14px;
    overflow:hidden;transition:transform .15s ease,border-color .15s ease}
  .card:hover{transform:translateY(-3px);border-color:#3b4230}
  .imgwrap{aspect-ratio:832/1472;background:#050604;overflow:hidden}
  .imgwrap img{width:100%;height:100%;object-fit:cover;display:block}
  figcaption{padding:13px 14px 15px}
  .quote{margin:0 0 7px;font-family:Georgia,"Times New Roman",serif;font-style:italic;
    font-size:14px;line-height:1.45;color:#f3ead2}
  .scene{margin:0 0 9px;font-size:11.5px;line-height:1.45;color:var(--muted);
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .nop{color:var(--muted);font-style:italic;font-family:inherit}
  .meta{margin:0;display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:var(--muted)}
  .meta .fn{font-family:"SF Mono",monospace}
  .empty{grid-column:1/-1;text-align:center;color:var(--muted);padding:60px 20px;
    border:1px dashed var(--line);border-radius:14px}
  footer{margin-top:50px;color:var(--muted);font-size:12px;text-align:center}
  @media(max-width:760px){.pipe{grid-template-columns:repeat(2,1fr)}.step::after{display:none}}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">
      <div class="logo">BV</div>
      <div>
        <h1>Binary Veritas — Daily Inspiration Engine</h1>
        <div class="tag">Hand-picked wisdom on AI-designed scenes · rendered locally with Ideogram 4</div>
      </div>
    </div>
    <div class="live"><span class="dot"></span> Live · auto-refresh {{REFRESH}}s · updated {{UPDATED}}</div>
  </header>

  <div class="section-label">How it works · every hour, fully local</div>
  <div class="pipe">
    <div class="step"><div class="ico">📜</div><div class="n">01 · curated</div><h3>Pick a quote</h3><p>A vetted Bible verse or famous quote is chosen — exact text, never paraphrased.</p></div>
    <div class="step"><div class="ico">✍️</div><div class="n">02 · gemma</div><h3>Design a scene</h3><p>The local gemma model invents a fitting scene to match the quote's mood.</p></div>
    <div class="step"><div class="ico">🖋️</div><div class="n">03 · Ideogram 4</div><h3>Render with text</h3><p>Ideogram 4 paints the scene and letters the quote crisply into the image.</p></div>
    <div class="step"><div class="ico">🖼️</div><div class="n">04 · SaveImage</div><h3>Portrait poster</h3><p>832×1472 image saved to output/BinaryVeritas/ — and shown below.</p></div>
  </div>

  <div class="section-label">At a glance</div>
  <div class="stats">
    <div class="stat"><div class="v gold">{{COUNT}}</div><div class="k">Posters made</div></div>
    <div class="stat"><div class="v">Hourly</div><div class="k">Cadence</div></div>
    <div class="stat"><div class="v">832×1472</div><div class="k">Resolution</div></div>
    <div class="stat"><div class="v sage">~20 min</div><div class="k">Per render</div></div>
    <div class="stat"><div class="v sky">Curated</div><div class="k">Quote source</div></div>
    <div class="stat"><div class="v">Ideogram 4</div><div class="k">Diffusion model</div></div>
  </div>
  <div class="note">Runs entirely on this Mac. Quotes are exact (driver-controlled); the scene is gemma-invented and varies every run. Server must run with <code>PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0</code>.</div>

  <div class="section-label">Generated posters · newest first</div>
  <div class="grid">
{{CARDS}}
  </div>

  <footer>Binary Veritas · inspiring words on AI imagery · this page rebuilds automatically whenever a new poster is created.</footer>
</div>
</body>
</html>
"""


if __name__ == "__main__":
    build()
