#!/usr/bin/env python3
"""Build the Binary Veritas live gallery infographic.

Scans output/BinaryVeritas/*.png, enriches each image with the gemma-written
prompt (pulled from ComfyUI's /history and cached so it survives restarts), and
writes a self-contained gallery/index.html: an infographic of the routine plus a
newest-first image grid. Designed to be re-run on every new image (launchd
WatchPaths), so the dashboard is always current.
"""
import html
import json
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG_DIR = ROOT / "output" / "BinaryVeritas"
GALLERY_DIR = ROOT / "gallery"
OUT_HTML = GALLERY_DIR / "index.html"
CACHE = GALLERY_DIR / "prompts_cache.json"
SERVER = "http://127.0.0.1:8188"
REFRESH_SECONDS = 90


def load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def history_prompts() -> dict:
    """Map saved filename -> gemma prompt text, from ComfyUI history (best effort)."""
    out = {}
    try:
        with urllib.request.urlopen(f"{SERVER}/history", timeout=5) as r:
            hist = json.load(r)
    except Exception:
        return out
    for rec in hist.values():
        outputs = rec.get("outputs", {})
        text = outputs.get("prompt_preview", {}).get("text")
        prompt = text[0].strip() if isinstance(text, list) and text else None
        for img in outputs.get("save", {}).get("images", []):
            if prompt and img.get("subfolder") == "BinaryVeritas":
                out[img["filename"]] = prompt
    return out


def collect():
    cache = load_cache()
    live = history_prompts()
    cache.update(live)  # newly-seen prompts win and persist
    pngs = sorted(IMG_DIR.glob("BV_*.png"), key=lambda p: p.stat().st_mtime, reverse=True)
    items = []
    for p in pngs:
        items.append({
            "filename": p.name,
            "rel": f"../output/BinaryVeritas/{p.name}",
            "mtime": p.stat().st_mtime,
            "when": datetime.fromtimestamp(p.stat().st_mtime).strftime("%b %d, %Y · %H:%M"),
            "prompt": cache.get(p.name, ""),
        })
    GALLERY_DIR.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1))
    return items


def render_cards(items) -> str:
    if not items:
        return (
            '<div class="empty">No images yet. The first one is rendering '
            '(~20 min) — this page refreshes itself automatically.</div>'
        )
    cards = []
    for it in items:
        prompt = html.escape(it["prompt"]) or '<span class="nop">prompt not recorded</span>'
        cards.append(f"""
      <figure class="card">
        <div class="imgwrap"><img loading="lazy" src="{html.escape(it['rel'])}" alt="{html.escape(it['filename'])}"></div>
        <figcaption>
          <p class="prompt">{prompt}</p>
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
<title>Binary Veritas — Generation Engine</title>
<style>
  :root{
    --bg:#05060a; --panel:#0c1018; --panel2:#0f1420; --line:#1b2334;
    --txt:#e6ebf5; --muted:#828ca6; --cyan:#22d3ee; --emerald:#34d399;
    --violet:#8b5cf6; --glow:0 0 24px rgba(34,211,238,.25);
  }
  *{box-sizing:border-box}
  body{margin:0;background:
      radial-gradient(1200px 600px at 80% -10%, rgba(139,92,246,.10), transparent 60%),
      radial-gradient(900px 500px at -10% 10%, rgba(34,211,238,.08), transparent 55%),
      var(--bg);
    color:var(--txt);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;}
  .wrap{max-width:1180px;margin:0 auto;padding:38px 22px 80px}
  code,.mono{font-family:"SF Mono",ui-monospace,Menlo,monospace}

  header{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:14px}
  .logo{width:46px;height:46px;border-radius:11px;display:grid;place-items:center;
    background:linear-gradient(135deg,var(--cyan),var(--violet));color:#04060c;font-weight:800;
    font-family:"SF Mono",monospace;box-shadow:var(--glow)}
  h1{font-size:23px;margin:0;letter-spacing:.3px}
  .tag{color:var(--muted);font-size:13px;margin-top:3px}
  .live{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);
    border:1px solid var(--line);border-radius:999px;padding:7px 13px;background:var(--panel)}
  .dot{width:8px;height:8px;border-radius:50%;background:var(--emerald);
    box-shadow:0 0 0 0 rgba(52,211,153,.6);animation:pulse 2s infinite}
  @keyframes pulse{0%{box-shadow:0 0 0 0 rgba(52,211,153,.5)}70%{box-shadow:0 0 0 9px rgba(52,211,153,0)}100%{box-shadow:0 0 0 0 rgba(52,211,153,0)}}

  .section-label{text-transform:uppercase;letter-spacing:2.5px;font-size:11px;color:var(--muted);
    margin:42px 0 16px;font-weight:600}

  /* pipeline */
  .pipe{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}
  .step{position:relative;background:linear-gradient(180deg,var(--panel2),var(--panel));
    border:1px solid var(--line);border-radius:14px;padding:18px 16px}
  .step .n{font-family:"SF Mono",monospace;font-size:12px;color:var(--cyan)}
  .step h3{margin:9px 0 6px;font-size:15px}
  .step p{margin:0;color:var(--muted);font-size:13px}
  .step::after{content:"→";position:absolute;right:-12px;top:50%;transform:translateY(-50%);
    color:var(--line);font-size:18px;z-index:2}
  .pipe .step:last-child::after{content:""}
  .step .ico{font-size:20px}

  /* stats */
  .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
  .stat{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:16px}
  .stat .v{font-size:22px;font-weight:700;color:var(--txt)}
  .stat .v.cyan{color:var(--cyan)} .stat .v.em{color:var(--emerald)} .stat .v.vi{color:var(--violet)}
  .stat .k{color:var(--muted);font-size:12px;margin-top:3px;text-transform:uppercase;letter-spacing:1px}

  .note{margin-top:14px;font-size:12.5px;color:var(--muted);border-left:2px solid var(--violet);
    padding:4px 0 4px 12px}

  /* gallery */
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:18px}
  .card{margin:0;background:var(--panel);border:1px solid var(--line);border-radius:14px;
    overflow:hidden;transition:transform .15s ease,border-color .15s ease}
  .card:hover{transform:translateY(-3px);border-color:#2b3550}
  .imgwrap{aspect-ratio:832/1472;background:#020306;overflow:hidden}
  .imgwrap img{width:100%;height:100%;object-fit:cover;display:block}
  figcaption{padding:12px 13px 14px}
  .prompt{margin:0 0 9px;font-size:12.5px;line-height:1.5;color:#c8d0e0;
    display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
  .nop{color:var(--muted);font-style:italic}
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
        <h1>Binary Veritas — Generation Engine</h1>
        <div class="tag">A local, self-writing image studio · Ideogram 4 on Apple Silicon</div>
      </div>
    </div>
    <div class="live"><span class="dot"></span> Live · auto-refresh {{REFRESH}}s · updated {{UPDATED}}</div>
  </header>

  <div class="section-label">How it works · every hour, fully local</div>
  <div class="pipe">
    <div class="step"><div class="ico">🕐</div><div class="n">01 · launchd</div><h3>Hourly trigger</h3><p>A macOS agent fires the driver every 60 minutes — no cloud, no API key.</p></div>
    <div class="step"><div class="ico">✍️</div><div class="n">02 · gemma</div><h3>Writes the prompt</h3><p>A local gemma model invents a fresh, seed-varied on-brand prompt in-graph.</p></div>
    <div class="step"><div class="ico">🎨</div><div class="n">03 · Ideogram 4</div><h3>Dual-model render</h3><p>28-step AuraFlow dual-model guider renders the scene on MPS.</p></div>
    <div class="step"><div class="ico">🖼️</div><div class="n">04 · SaveImage</div><h3>Portrait PNG</h3><p>832×1472 image saved to output/BinaryVeritas/ — and shown below.</p></div>
  </div>

  <div class="section-label">At a glance</div>
  <div class="stats">
    <div class="stat"><div class="v cyan">{{COUNT}}</div><div class="k">Images made</div></div>
    <div class="stat"><div class="v">Hourly</div><div class="k">Cadence</div></div>
    <div class="stat"><div class="v">832×1472</div><div class="k">Resolution</div></div>
    <div class="stat"><div class="v em">~20 min</div><div class="k">Per render</div></div>
    <div class="stat"><div class="v vi">gemma</div><div class="k">Prompt engine</div></div>
    <div class="stat"><div class="v">Ideogram 4</div><div class="k">Diffusion model</div></div>
  </div>
  <div class="note">Runs entirely on this Mac. Each prompt is written by the local gemma model, so no two images repeat. Server must run with <code>PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0</code>.</div>

  <div class="section-label">Generated images · newest first</div>
  <div class="grid">
{{CARDS}}
  </div>

  <footer>Binary Veritas · generated by ComfyUI + Ideogram 4 · this page rebuilds automatically whenever a new image is created.</footer>
</div>
</body>
</html>
"""


if __name__ == "__main__":
    build()
