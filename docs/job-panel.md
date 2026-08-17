# Job Panel

One page at **http://127.0.0.1:8199** controlling the prompt, settings, and
schedule of every scheduled ComfyUI job on this Mac.

Run by `com.binaryveritas.panel` (KeepAlive). Operate it like any other job:
`jobctl status panel`, `jobctl tail panel -f`, `jobctl reload panel`.

## What it edits

| Surface | Stored in | Takes effect |
|---|---|---|
| Prompt and settings | `jobs/<id>/config.json` | next scheduled run — launchd spawns a fresh process each time |
| Schedule | `launchd/<label>.plist` and `~/Library/LaunchAgents/<label>.plist` | immediately; the job is booted out and back in |

Only keys that differ from the driver's own default are stored. Deleting a
`config.json` restores every default:

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "import scripts.jobcfg as j; j.save('ideogram', {})"
```

## If something goes wrong

The panel cannot break a render job. Every driver reads its config through
`jobcfg.load`, which returns `{}` on a missing, unparseable, or invalid file and
falls back to the literal defaults still present in the source. Worst case,
delete `jobs/*/config.json` and every job runs exactly as it did before the
panel existed.

Backups of everything the panel overwrites:

- `logs/panel/config-backups/<job>.<timestamp>.json`
- `logs/panel/plist-backups/<label>.<timestamp>.plist`

To restore a schedule by hand:

```bash
cd /Users/nterlace/Apps/ComfyUI
cp logs/panel/plist-backups/com.binaryveritas.demotivator.<ts>.plist \
   launchd/com.binaryveritas.demotivator.plist
cp launchd/com.binaryveritas.demotivator.plist ~/Library/LaunchAgents/
bash scripts/jobctl.sh reload demotivator
```

## Editing an instruction

The instruction fields are `str.format` templates and the panel validates them
on save. Two rules:

- **Double every literal brace.** The embedded JSON example must be written
  `{{"high_level_description": ...}}`. A single brace is rejected.
- **Use only the placeholders the job supplies.** Binary Veritas passes
  `{quote}`, `{source}`, and `{subject}`; Demotivator and Background pass
  `{subject}` only. All of them must appear.

**Preview prompt** on the Prompt tab runs the instruction through gemma and
shows the scene JSON without queueing an image — seconds, versus the 20–80
minutes a full Binary Veritas run can take. It shares the ComfyUI queue, so it
waits behind an in-progress render.

## Following a log live

The front end only ever fetches a log tail (`GET /api/jobs/{id}/log`); it does
not use the panel's server-sent-events endpoint. That endpoint is still there
and still works — follow a job's primary log live by curling it directly:

```bash
curl -N http://127.0.0.1:8199/api/jobs/ideogram/log/stream
```

## Security

The panel writes `~/Library/LaunchAgents` and runs `launchctl`. It has no
authentication and is safe only because it binds `127.0.0.1`. Do not change the
bind address, and do not put it behind a tunnel or reverse proxy without adding
authentication first.

## Not covered

Editing the quote and caption banks (`scripts/bv_quotes.py`,
`scripts/demo_quotes.py`) and the ContentOps bridge jobs. See the follow-ups in
`docs/superpowers/specs/2026-08-17-comfyui-job-panel-design.md`.
