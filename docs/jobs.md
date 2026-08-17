# Jobs — unified review & operations

All scheduled/daemon work on this Mac Mini runs as **launchd user agents** in
`~/Library/LaunchAgents/`. Two live systems, seven jobs. Manage them all with one
tool: [`scripts/jobctl.sh`](../scripts/jobctl.sh).

> hermes gateway (`ai.hermes.gateway`) is a separate project and out of scope here.

---

## Inventory

| Label | System | Trigger type | Cadence | Logs |
|---|---|---|---|---|
| `com.binaryveritas.comfyui-server` | Binary Veritas | **daemon** | RunAtLoad + KeepAlive | `logs/comfyui-server.{err,out}.log` |
| `com.binaryveritas.ideogram` | Binary Veritas | **periodic** | StartInterval 3600s | `logs/binary_veritas.log`, `logs/launchd.{out,err}.log` |
| `com.binaryveritas.demotivator` | Demotivator | **periodic** | StartCalendarInterval :30, hours 1–19 only (**paused 20:00–01:30**, see below) | `logs/demotivator.log`, `logs/demotivator.launchd.{out,err}.log` |
| `com.binaryveritas.background` | Background | **periodic** | StartCalendarInterval 21:00 daily, no RunAtLoad | `logs/background.log`, `logs/background.launchd.{out,err}.log` |
| `com.binaryveritas.gallery` | Binary Veritas | **reactive** | WatchPaths `output/BinaryVeritas` | `logs/gallery.{out,err}.log` |
| `com.contentops.bridge-comfyui` | ContentOps | **daemon** | RunAtLoad + KeepAlive | `../ContentOps/logs/bridge-comfyui.{out,err}.log` |
| `com.contentops.bridge-contentauto` | ContentOps | **daemon** | RunAtLoad + KeepAlive | `../ContentOps/logs/bridge-contentauto.{out,err}.log` |
| `com.contentops.bridge-iphonefarm` | ContentOps | **daemon** | RunAtLoad + KeepAlive | `../ContentOps/logs/bridge-iphonefarm.{out,err}.log` |

**Binary Veritas** renders one quote-poster per hour (see
[binary-veritas-routine.md](binary-veritas-routine.md)). **ContentOps bridges**
are long-poll workers: each GETs `http://127.0.0.1:4000/api/v1/bridge/commands/next`
(25s wait) + posts a heartbeat, executing commands the control-plane dispatches.

**Background** renders one 7680x2880 wallpaper per night for the six-monitor
wall (see
[superpowers/specs/2026-08-16-large-background-design.md](superpowers/specs/2026-08-16-large-background-design.md)).
It is the only job here that occupies the GPU for over an hour — 46 tiled
img2img passes, roughly 80 minutes — which is why **the demotivator is paused
20:00–01:30**. The two colliding is not hypothetical: a measured collision held
the ComfyUI queue for 23 minutes and evicted z-image from RAM, and an
unprotected run lost two tiles to it.

The background job waits for an idle queue before starting and logs its
progress while waiting, so a long silent gap in `background.log` means a stuck
server rather than a stuck job.

---

## The three trigger patterns (pick one per job)

| Pattern | Keys | Use when |
|---|---|---|
| **daemon** | `RunAtLoad` + `KeepAlive` + `ThrottleInterval` | a long-running process that must always be up and restart on crash (a server, a poll worker). |
| **periodic** | `StartInterval` (seconds) | run a script on a fixed clock. launchd runs one instance at a time — a long run just skips the next fire. |
| **reactive** | `WatchPaths` (array of paths) | run when a file/dir changes (e.g. rebuild a gallery when a new image lands). |

All three also take `RunAtLoad` (run once at login) and
`StandardOutPath`/`StandardErrorPath` for logs.

---

## jobctl — one command for everything

```bash
scripts/jobctl.sh <cmd> <name>
```
Names are loose: `ideogram`, `bridge-comfyui`, or the full `com.…` label all work.

| Command | Does |
|---|---|
| `jobctl list` | table of every job: loaded? / pid / last-exit (⚠ on non-zero) |
| `jobctl status <name>` | state / pid / last exit for one job |
| `jobctl tail <name> [-f]` | tail that job's log(s); `-f` to follow |
| `jobctl run <name>` | run now (`kickstart -k`) |
| `jobctl edit <name>` | `$EDITOR` the plist, lint it, then reload |
| `jobctl reload <name>` | apply plist changes (bootout + bootstrap) |
| `jobctl stop <name>` / `start <name>` | bootout / bootstrap |
| `jobctl new` | scaffold + load a brand-new job (see below) |

Under the hood these are the raw commands, in the `gui/$(id -u)` domain:
```bash
launchctl print     gui/$(id -u)/<label>     # status
launchctl kickstart -k gui/$(id -u)/<label>  # run now
launchctl bootout   gui/$(id -u)/<label>     # stop  (KeepAlive jobs stay down)
launchctl bootstrap gui/$(id -u) <plist>     # start / load
```
`bootout` is async — if a `bootout` immediately followed by `bootstrap` fails
with `Input/output error`, wait ~3s between them (jobctl already does).

---

## Editing a job

```bash
jobctl edit ideogram        # opens the plist, lints, reloads on save
```
Change cadence by editing `StartInterval`; change env by editing
`EnvironmentVariables`. On save jobctl runs `plutil -lint` and **refuses to
reload an invalid plist** so a typo can't take the job down.

Source-of-truth plist copies live in the repos, not just `~/Library/LaunchAgents`:
- Binary Veritas: [`launchd/`](../launchd/)
- ContentOps: `~/Apps/ContentOps/infra/launchd/`

After editing a live plist, copy it back to the repo copy so it's version-controlled.

## Adding a new job

```bash
jobctl new
```
Interactive: asks for label, program + args, working dir, and trigger type
(daemon / interval / watchpath). It fills [`launchd/TEMPLATE.plist`](../launchd/TEMPLATE.plist),
`plutil -lint`s the result, writes it to `~/Library/LaunchAgents/`, and bootstraps
it. Then add the new label to the `JOBS` array near the top of `jobctl.sh` so
`list`/`tail`/etc. know about it.

---

## Secrets (ContentOps bridges)

Bridge tokens are **not** stored in the plists. Each bridge plist runs
`bridges/run-bridge.sh <name>`, which sources `~/Apps/ContentOps/.env.bridge`
(mode `600`, git-ignored), exports that bridge's `CONTENTOPS_BRIDGE_TOKEN`, and
`exec`s the worker.

- Edit a token: edit `~/Apps/ContentOps/.env.bridge`, then `jobctl reload bridge-<name>`.
- Confirm auth after a reload: `jobctl tail bridge-<name>` should show
  `heartbeat "… 200 OK"` and `commands/next … 204 No Content` — **not** `401`.
- If a token ever leaks, rotate it in the control-plane and update `.env.bridge`.

---

## Log rotation

Job logs had **no rotation** and `comfyui-server.err.log` had grown to ~4.7 MB
(inference INFO + progress bars land on stderr). A newsyslog drop-in fixes it.

**Install (one-time, the only step needing sudo):**
```bash
sudo cp launchd/newsyslog-jobs.conf /etc/newsyslog.d/binaryveritas.conf
sudo newsyslog -nv        # dry-run: shows what it WOULD rotate
sudo newsyslog            # force a pass now
```
Rotates each log past 1 MB, keeps 5 gzip'd generations (`.0.gz …`). newsyslog
runs daily on its own after install.

**Caveat — always-open daemon logs.** The 4 daemon jobs (`comfyui-server`, the 3
bridges) hold their log file open, so after newsyslog renames it they keep
writing to the *archived* file until the job restarts. To reclaim space
immediately after a rotation, `jobctl reload <that-job>` (it reopens the fresh
file). The `ideogram` and `gallery` jobs reopen their log on every fire, so they
rotate cleanly with no action. `KeepAlive` daemons also naturally reopen on their
next crash/restart, so this only matters if you want space back *right now*.

---

## Health check (run anytime)

```bash
scripts/jobctl.sh list
```
All seven should read `loaded=yes`. Daemons show a live `pid` and
`last-exit=(never exited)`; the periodic/reactive jobs show `pid=-` and
`last-exit=0` when idle. A numeric non-zero last-exit gets a ⚠ — then
`jobctl tail <name>` to see why.
