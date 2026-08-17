# ComfyUI Job Panel — Design

**Date:** 2026-08-17
**Status:** approved design, not yet implemented

## Problem

Every scheduled ComfyUI job on this Mac is configured by editing Python source
and hand-editing launchd plists. The prompt instructions that shape each job's
output (`SCENE_INSTRUCTION`, `INSTRUCTION`, `SUBJECT_POOL`) are module-level
constants; render settings live inside workflow template JSON; schedules live in
`launchd/*.plist` and are applied with `scripts/jobctl.sh`. Changing a job means
opening three files and knowing which one owns which knob.

The goal is one local web panel that owns all three surfaces — prompt, settings,
schedule — for every ComfyUI job, plus the operational actions (run now, log
tail, recent output) that today require a terminal.

## Scope

**In scope — five launchd jobs:**

| Job | Label | Editor |
|---|---|---|
| Binary Veritas | `com.binaryveritas.ideogram` | full: prompt, settings, schedule |
| Demotivator | `com.binaryveritas.demotivator` | full: prompt, settings, schedule |
| Background | `com.binaryveritas.background` | full: prompt, settings, schedule |
| Gallery | `com.binaryveritas.gallery` | status, control, logs, schedule |
| ComfyUI server | `com.binaryveritas.comfyui-server` | status, control, logs |

**Explicitly out of scope for v1:**

- Editing the text banks — `scripts/bv_quotes.py` (~940 quotes) and
  `scripts/demo_quotes.py` (537 lines of curated caption/subject triples). A
  bank editor is a meaningfully larger feature with a different UI shape
  (search, add, delete, dedupe against the shuffle bag). Follow-up project.
- The three `com.contentops.bridge-*` jobs.
- Any auth, TLS, or remote access. The panel is loopback-only by design.

## Architecture

A standalone aiohttp server, its own launchd agent, serving a single-page
vanilla front end plus a JSON API. Standalone rather than a ComfyUI custom-node
tab because the panel must survive — and be able to control — a ComfyUI server
restart.

aiohttp rather than Flask or FastAPI because aiohttp is already installed in
`venv` as a ComfyUI dependency; the other two would be new dependencies for no
gain. The front end is plain HTML/CSS/JS with no build step, reusing the dark
token palette from `custom_nodes/comfyui_ideogram4_prompt/docs/guide.html`.

```
panel/
  index.html                  single page
  app.js                      schema-driven form rendering, API client
  style.css                   tokens lifted from guide.html
jobs/
  registry.json               job id -> label, driver, plist, logs, outputs, capabilities
  ideogram/schema.json        field declarations
  ideogram/config.json        current values (only non-default keys)
  demotivator/{schema,config}.json
  background/{schema,config}.json
scripts/
  jobcfg.py                   load()/validate() — imported by drivers AND server
  panel_server.py             aiohttp app, 127.0.0.1:8199
  panel_sched.py              schedule model <-> plist trigger block
launchd/
  com.binaryveritas.panel.plist   RunAtLoad + KeepAlive
logs/panel/
  panel.log
  plist-backups/<label>.<ts>.plist
  config-backups/<job>.<ts>.json
```

Four units with one job each: `jobcfg` owns config read/validate/write,
`panel_sched` owns the plist trigger block, `panel_server` owns HTTP and
`launchctl`, `app.js` owns rendering. `jobcfg` is the only one the drivers
import, and it has no dependency on the other three.

## Config layer

### Why a config file at all

The drivers' constants cannot be edited from a browser without either a config
layer or rewriting tracked Python source on every save. A config layer wins:
saves never dirty git, and a malformed save cannot break a job.

### Schema and config

`jobs/<id>/schema.json` declares fields. `jobs/<id>/config.json` holds only the
keys that differ from the driver's own default, so a config file is small and a
deleted config file means "everything default".

```json
{
  "fields": [
    {"key": "scene_instruction", "type": "textarea", "rows": 20,
     "label": "Scene instruction", "help": "Sent to gemma. {subject} is substituted."},
    {"key": "subject_pool", "type": "list[str]", "label": "Subject pool", "min_items": 1},
    {"key": "moods", "type": "multiselect", "options": ["inspirational","energetic","calm","retro"]},
    {"key": "max_attempts", "type": "int", "min": 1, "max": 8, "default": 4,
     "help": "Re-rolls past Ideogram safety blocks."},
    {"key": "width", "type": "int", "min": 256, "max": 2048, "step": 16, "default": 832},
    {"key": "height", "type": "int", "min": 256, "max": 2048, "step": 16, "default": 1472},
    {"key": "steps", "type": "int", "min": 1, "max": 60, "default": 28},
    {"key": "gemma", "type": "str", "default": "gemma4_e4b_it_fp8_scaled.safetensors"}
  ]
}
```

### The `template` field type

The instruction strings are `str.format` templates, and they are the single most
dangerous thing the panel exposes. Two ways a browser edit breaks a job at
runtime, both silent until the next scheduled run:

- **Unescaped braces.** Every instruction embeds a literal JSON example whose
  braces are doubled (`{{"high_level_description": ...}}`). Typing one single
  brace makes `.format()` raise `ValueError: expected '}' before end of string`.
- **Wrong placeholder.** Each driver calls `.format()` with a fixed key set —
  ideogram passes `quote`, `source`, `subject`; demotivator and background pass
  `subject` only. An added `{tone}` raises `KeyError`, a deleted `{subject}`
  silently stops steering gemma.

So `template` fields declare their key set, and validation requires the set of
placeholders actually used to equal the set declared — extracted with
`string.Formatter().parse()`, which resolves `{{` escapes correctly and raises
`ValueError` on a lone brace. A save that fails this check is rejected with the
offending placeholder named, and nothing is written.

### Driver integration

Drivers gain one import and one lookup per constant. The existing literal stays
in place as the fallback argument, so a missing, unreadable, or schema-invalid
config file leaves the job running exactly as it does today:

```python
from scripts import jobcfg
CFG = jobcfg.load("ideogram")          # {} on any failure, logs a warning

MAX_ATTEMPTS = CFG.get("max_attempts", 4)
MOODS        = CFG.get("moods", ["inspirational", "energetic", "calm", "retro"])
```

launchd spawns a fresh process per run, so a config edit takes effect on the
next run with no reload and no restart.

### Where each knob actually lives

Three different homes, which is exactly why the panel is worth building:

1. **Driver constants** — `MAX_ATTEMPTS`, `MOODS`, `SUBJECT_POOL`,
   `SCENE_INSTRUCTION`, `GEMMA`. Read via `CFG.get`.
2. **Workflow template JSON** — width, height, steps, cfg. The drivers already
   patch graph nodes before submitting (`graph["clip_encode"]["inputs"]["text"]`,
   `graph["noise"]["inputs"]["noise_seed"]`), so config-driven overrides use the
   same mechanism. Node ids are consistent across all four templates: `latent`
   (width/height), `scheduler` or `sampler` (steps/denoise), `guider` and
   `cfgoverride` (cfg).
3. **argparse defaults** — `bg_generate.py` only. Its plist passes `--out` and
   `--prune 30`; every other setting is an argparse default. Config supplies the
   default (`default=CFG.get("steps", 8)`), so an explicit CLI flag still wins
   and manual runs are unaffected.

### Field inventory

**ideogram** — `scene_instruction`, `subject_pool` (20 entries), `moods`,
`max_attempts`, `width`, `height`, `steps`, `gemma`.

**demotivator** — `scene_instruction`, `moods` (`classic`, `cinematic`,
`vintage`, `stark`), `max_attempts`, `width`, `height`, `steps`, `gemma`.

**background** — `instruction`, `subject_pool` (16 entries), `tile_prompt`,
`base_width`, `base_height`, `steps`, `denoise`, `tile`, `overlap`, `prune`,
`tile_poll_tries`, `gemma`. `TARGET_W`/`TARGET_H` (7680x2880) are **not**
exposed: they describe the physical monitor wall, not a preference.

## Schedule layer

### Model

One JSON shape per mode, covering all five current jobs:

```json
{"mode": "interval",  "seconds": 3600}
{"mode": "daily_at",  "time": "21:00"}
{"mode": "times",     "times": ["02:00", "14:00"]}
{"mode": "hourly_at", "minute": 30, "pause": {"from": "20:00", "to": "01:30"}}
{"mode": "watch",     "paths": ["/Users/nterlace/Apps/ComfyUI/output/BinaryVeritas"]}
{"mode": "keepalive", "throttle": 30}
```

`keepalive` exists so the ComfyUI server job parses cleanly and its trigger can
be displayed, but it is **read-only in the UI** — that job's editor offers status,
control, and logs only. Turning the ComfyUI server into a scheduled job, or
changing its throttle from a browser, is not a thing the panel should make easy.

`hourly_at` with `pause` compiles to the 19-entry `StartCalendarInterval` array
the demotivator job runs today, so the RAM-collision pause window is expressed
as two time fields instead of hand-maintained XML. The window is half-open,
`[from, to)`: with `20:00`–`01:30`, hours 20 through 00 are dropped and the
01:30 entry is kept — exactly the 19 entries in the current plist.

On load, each plist is parsed back into this model. A plist whose trigger block
does not map to any mode is displayed read-only with its raw XML, and the editor
refuses to save — the panel never guesses at a schedule it does not understand.

### Write path

The order matters; each step is a guard for the next.

1. Validate the model (times in range, minute 0-59, watch paths exist).
2. Compile to a trigger block and splice it into the existing plist **as text**,
   not via `plistlib`. `plistlib` round-trips drop XML comments, and the
   demotivator and background plists carry comments explaining the RAM-collision
   pause and the deliberate absence of `RunAtLoad`. Everything outside the
   trigger block stays byte-identical.

   The renderer reproduces the formatting already in use, so an unedited job
   re-renders byte-identically rather than churning the file:

   | Key | Form |
   |---|---|
   | `StartInterval` | `<integer>N</integer>` on its own line |
   | `StartCalendarInterval`, one time | multi-line `<dict>`, each key and value on its own line |
   | `StartCalendarInterval`, many times | `<array>`, one compact `<dict>...</dict>` per line |
   | `WatchPaths` | `<array>`, one `<string>` per line |

   Base indent four spaces, four more per level.
3. `plutil -lint` the result. Fail → abort, nothing on disk has changed.
4. Copy the current plist to `logs/panel/plist-backups/<label>.<ts>.plist`.
5. Write the repo copy `launchd/<label>.plist`, then the installed copy
   `~/Library/LaunchAgents/<label>.plist`. Both are real files and are currently
   byte-identical; the panel keeps them that way so the repo stays the source of
   truth and `jobctl` continues to work.
6. `launchctl bootout` then `bootstrap`. If bootstrap fails, restore the backup
   to both paths, bootstrap the restored plist, and return the error — a failed
   schedule edit must never leave a job unloaded.

## HTTP API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/jobs` | registry + live status (loaded, pid, last exit) for all jobs |
| GET | `/api/jobs/{id}/schema` | field declarations |
| GET · PUT | `/api/jobs/{id}/config` | current values · validated save |
| GET · PUT | `/api/jobs/{id}/schedule` | parsed model · validated save + reload |
| POST | `/api/jobs/{id}/action` | `{"action": "run"\|"start"\|"stop"\|"reload"}` |
| GET | `/api/jobs/{id}/log?lines=200` | tail; `Accept: text/event-stream` follows |
| GET | `/api/jobs/{id}/outputs?n=6` | recent output filenames + mtimes |
| GET | `/api/jobs/{id}/outputs/{name}` | image bytes, resized for thumbnails |
| POST | `/api/jobs/{id}/preview` | dry-run: gemma with current settings, returns scene JSON |

`preview` is the fast feedback loop for prompt edits. It submits only the
`CLIPLoader` + `TextGenerate` + `PreviewAny` sub-graph the drivers already use
for scene generation, so it returns in seconds and queues no image render — as
opposed to the 20-80 minutes a full Binary Veritas run can take.

## Front end

One page. Left rail lists the five jobs with a status dot. Selecting a job opens
tabs: **Prompt** (the instruction textarea and subject pool, with the preview
button), **Settings** (remaining schema fields), **Schedule** (mode selector
plus the generated plist snippet, shown before saving), **Activity** (status,
action buttons, log tail, recent output thumbnails).

Forms are generated from `schema.json` — one renderer per field type. Adding a
knob later is a schema edit and a `CFG.get` call, with no panel code to touch.

Unsaved changes are held client-side and saved explicitly; the panel never
writes on keystroke. Schedule saves show a confirm step with the compiled XML,
because that write reloads a running job.

## Error handling and safety

- **Bind address.** `127.0.0.1` only, never `0.0.0.0`. The panel executes
  `launchctl` and writes files under `~/Library/LaunchAgents`, so it is
  unauthenticated only because it is unreachable off-host. This is the one
  invariant that must not be relaxed for convenience.
- **No shell.** Every `launchctl` and `plutil` call is a fixed argv list passed
  to `asyncio.create_subprocess_exec`. No string interpolation into a shell.
- **Allowlist.** Job ids are validated against `registry.json` before touching
  any path, so `{id}` can never traverse into an arbitrary plist, log, or image.
- **Atomic writes.** Config and plist writes go to a temp file in the same
  directory, then `os.replace`. A crash mid-write cannot leave a truncated file.
- **Backups.** Every config and plist write copies the previous version into
  `logs/panel/` first, timestamped.
- **Degradation.** `jobcfg.load` returns `{}` on any failure — missing file, bad
  JSON, schema violation — and logs it. Every driver keeps its literal defaults.
  The panel being broken, or its config files being deleted outright, leaves all
  five jobs running as they do today.

## Testing

- **Round-trip, the load-bearing test.** For each of the five installed plists:
  parse → model → compile → assert the trigger block is byte-identical to the
  original, and assert the surrounding file including comments is unchanged.
  This is what protects the demotivator pause window.
- **Schedule validation.** Out-of-range minutes, malformed times, nonexistent
  watch paths, and unmappable trigger blocks all rejected without a write.
- **Config.** Schema validation per field type; `jobcfg.load` returns `{}` for
  missing, unparseable, and schema-invalid files; atomic write leaves no temp
  file behind.
- **API.** aiohttp test client against a fixture registry pointing at temp-dir
  plists, with `launchctl` stubbed — including the bootstrap-fails-so-restore
  path, asserting both plist copies are back to their original bytes and the job
  is bootstrapped again.
- **Driver fallbacks.** Each driver imports and runs with no config file present
  and produces the same constants it has today.
- **Manual acceptance.** Start the panel, change the demotivator minute from 30
  to 35, confirm the repo plist, the installed plist, and `launchctl print` all
  agree, then change it back.

## Follow-ups

1. Text bank editor for `bv_quotes.py` and `demo_quotes.py`.
2. ContentOps bridge jobs in the registry.
3. Auto-discovery of new jobs from the `jobctl.sh` JOBS array, so a job scaffolded
   with `jobctl new` appears in the panel without a registry edit.
