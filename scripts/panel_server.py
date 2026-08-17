#!/usr/bin/env python3
"""Control panel for the scheduled ComfyUI jobs.

Serves panel/ plus a JSON API on 127.0.0.1:8199. It writes plists and runs
launchctl, so it is unauthenticated ONLY because it is unreachable off-host.
Never bind 0.0.0.0.

aiohttp is used because ComfyUI already depends on it; nothing new is installed.
"""
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

from aiohttp import web

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import jobcfg, panel_preview, panel_sched  # noqa: E402

PANEL_DIR = ROOT / "panel"
REGISTRY_PATH = ROOT / "jobs" / "registry.json"

HOST = "127.0.0.1"  # never 0.0.0.0 — see the module docstring
PORT = 8199

PREVIEW_POLL_SECONDS = 5
PREVIEW_MAX_WAIT = 180  # gemma alone is fast; this only matters behind a busy queue

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

ACTIONS = {"run", "start", "stop", "reload"}

MAX_LOG_LINES = 2000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def _domain() -> str:
    return f"gui/{os.getuid()}"


def load_registry() -> dict[str, dict]:
    """Registry keyed by id, with every path resolved against the repo root."""
    raw = json.loads(REGISTRY_PATH.read_text())
    jobs = {}
    for job in raw["jobs"]:
        entry = dict(job)
        entry["plist_path"] = ROOT / job["plist"]
        entry["log_paths"] = [ROOT / p for p in job["logs"]]
        entry["output_path"] = ROOT / job["output_dir"] if job["output_dir"] else None
        jobs[job["id"]] = entry
    return jobs


def job_or_404(request: web.Request) -> dict:
    job_id = request.match_info["job_id"]
    if not _ID_RE.match(job_id):
        raise web.HTTPNotFound(text=json.dumps({"error": "unknown job"}),
                               content_type="application/json")
    job = request.app["registry"].get(job_id)
    if job is None:
        raise web.HTTPNotFound(text=json.dumps({"error": f"unknown job {job_id}"}),
                               content_type="application/json")
    return job


def _err(message: str, status: int = 400) -> web.Response:
    return web.json_response({"error": message}, status=status)


async def _status(runner, label: str) -> dict:
    """Parse `launchctl print` for one job.

    Runs the (synchronous, possibly injected-for-tests) runner in a thread so
    an async handler awaiting this never blocks the event loop on a real
    `launchctl print` -- get_jobs calls this once per job, every poll.
    """
    domain = f"gui/{os.getuid()}"
    proc = await asyncio.to_thread(
        runner, ["/bin/launchctl", "print", f"{domain}/{label}"],
        capture_output=True, text=True)
    if proc.returncode != 0:
        return {"loaded": False, "pid": None, "last_exit": None, "state": None}

    def field(pattern, cast=str):
        m = re.search(pattern, proc.stdout, re.MULTILINE)
        if not m:
            return None
        try:
            return cast(m.group(1).strip())
        except ValueError:
            return None

    return {
        "loaded": True,
        "pid": field(r"^\s*pid = (\d+)", int),
        "last_exit": field(r"^\s*last exit code = (\d+)", int),
        "state": field(r"^\s*state = (\S+)"),
    }


async def get_jobs(request: web.Request) -> web.Response:
    runner = request.app["runner"]
    out = []
    for job in request.app["registry"].values():
        out.append({
            "id": job["id"],
            "title": job["title"],
            "label": job["label"],
            "editable": job["editable"],
            "schedule_editable": job["schedule_editable"],
            "has_outputs": job["output_path"] is not None,
            "status": await _status(runner, job["label"]),
            "schedule": panel_sched.parse(job["plist_path"]),
        })
    return web.json_response({"jobs": out})


async def get_schema(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["editable"]:
        return _err(f"{job['title']} has no editable settings", 404)
    return web.json_response(jobcfg.load_schema(job["id"]))


async def get_config(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["editable"]:
        return _err(f"{job['title']} has no editable settings", 404)
    return web.json_response({
        "values": jobcfg.load(job["id"]),
        "defaults": jobcfg.defaults(job["id"]),
    })


async def put_config(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["editable"]:
        return _err(f"{job['title']} has no editable settings", 404)
    try:
        values = await request.json()
    except json.JSONDecodeError:
        return _err("body is not valid JSON")
    try:
        jobcfg.save(job["id"], values)
    except jobcfg.ConfigError as e:
        return _err(str(e))
    return web.json_response({"ok": True, "values": jobcfg.load(job["id"])})


def _upstream_http_error(e: urllib.error.HTTPError) -> str:
    """ComfyUI answered but rejected the request -- distinct from unreachable.

    HTTPError is an OSError subclass, so without this a live-but-erroring
    ComfyUI would be reported as "not reachable", sending someone debugging
    the wrong thing. Mirrors binary_veritas_generate.py's own /prompt
    error handling.
    """
    body = e.read().decode("utf-8", "replace")[:300]
    return f"ComfyUI rejected the request (HTTP {e.code}): {body}"


async def post_preview(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["editable"]:
        return _err(f"{job['title']} has no prompt to preview", 404)
    try:
        values = await request.json()
    except json.JSONDecodeError:
        return _err("body is not valid JSON")

    try:
        graph = panel_preview.build_graph(job["id"], values, seed=random.randint(0, 2**31 - 1))
    except jobcfg.ConfigError as e:
        return _err(str(e))

    try:
        pid = await asyncio.to_thread(panel_preview.submit, graph)
    except urllib.error.HTTPError as e:
        return _err(_upstream_http_error(e), 502)
    except RuntimeError as e:
        return _err(str(e), 502)
    except OSError as e:
        return _err(f"ComfyUI is not reachable at {panel_preview.SERVER} ({e})", 502)

    waited = 0
    while waited < PREVIEW_MAX_WAIT:
        await asyncio.sleep(PREVIEW_POLL_SECONDS)
        waited += PREVIEW_POLL_SECONDS
        try:
            outputs = await asyncio.to_thread(panel_preview.fetch, pid)
        except urllib.error.HTTPError as e:
            return _err(_upstream_http_error(e), 502)
        except RuntimeError as e:
            return _err(str(e), 502)
        except OSError as e:
            return _err(f"lost contact with ComfyUI ({e})", 502)
        if outputs:
            text = (outputs.get("out", {}).get("text") or [""])[0]
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            return web.json_response({
                "prompt": graph["gen"]["inputs"]["prompt"],
                "text": text,
                "parsed": parsed,
            })

    return _err(
        f"no result after {PREVIEW_MAX_WAIT}s — the ComfyUI queue is probably busy "
        f"with a render",
        504,
    )


async def get_schedule(request: web.Request) -> web.Response:
    job = job_or_404(request)
    model = panel_sched.parse(job["plist_path"])
    editable = job["schedule_editable"] and model["mode"] != "unknown"
    preview = ""
    if editable:
        try:
            preview = panel_sched.render_trigger(model)
        except panel_sched.ScheduleError:
            editable = False
    return web.json_response({
        "schedule": model,
        "editable": editable,
        "preview": preview,
    })


async def preview_schedule(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["schedule_editable"]:
        return _err(f"{job['title']}'s schedule is not editable from the panel")
    try:
        model = await request.json()
        return web.json_response({"preview": panel_sched.render_trigger(model)})
    except json.JSONDecodeError:
        return _err("body is not valid JSON")
    except panel_sched.ScheduleError as e:
        return _err(str(e))


async def put_schedule(request: web.Request) -> web.Response:
    job = job_or_404(request)
    if not job["schedule_editable"]:
        return _err(f"{job['title']}'s schedule is not editable from the panel")
    try:
        model = await request.json()
    except json.JSONDecodeError:
        return _err("body is not valid JSON")
    try:
        result = await asyncio.to_thread(
            panel_sched.install, job["plist_path"], model, runner=request.app["runner"])
    except panel_sched.ScheduleError as e:
        message = str(e)
        if message.startswith("UNLOADED:"):
            # install() couldn't roll back: the job is now stopped, and a 400
            # answered by a toast that auto-hides after a few seconds is the
            # only trace of it if nobody is watching the tab. Print to stderr
            # so launchd captures it into logs/panel.err.log, and answer 500
            # -- this is a failure that left something broken, not a merely
            # rejected input -- so app.js can key off it to keep the toast up.
            print(f"panel_server: {message}", file=sys.stderr)  # noqa: T201 - launchd captures stderr
            return _err(message, 500)
        return _err(message)
    except OSError as e:
        return _err(f"could not write the plist: {e}", 500)
    return web.json_response({
        "ok": True,
        "backup": result["backup"],
        "schedule": panel_sched.parse(job["plist_path"]),
    })


async def post_action(request: web.Request) -> web.Response:
    job = job_or_404(request)
    try:
        action = (await request.json()).get("action")
    except json.JSONDecodeError:
        return _err("body is not valid JSON")
    if action not in ACTIONS:
        return _err(f"unknown action {action!r}; expected one of {sorted(ACTIONS)}")

    runner = request.app["runner"]
    label, target = job["label"], f"{_domain()}/{job['label']}"
    installed = str(panel_sched.LAUNCH_AGENTS / f"{label}.plist")

    # Each step is (argv, decisive). A `bootout` is never decisive: an
    # already-stopped job failing to boot out is the expected outcome for any
    # action, not an error (mirrors panel_sched.install's "not loaded is
    # fine"). What decides success is the LAST non-bootout command: the
    # kickstart for `run`, the bootstrap for `start`/`reload`, nothing for
    # `stop`. The decisive step is always last, so failing it never leaves a
    # later step unrun.
    if action == "run":
        steps = [(["/bin/launchctl", "kickstart", "-k", target], True)]
    elif action == "stop":
        steps = [(["/bin/launchctl", "bootout", target], False)]
    elif action == "start":
        steps = [(["/bin/launchctl", "bootstrap", _domain(), installed], True)]
    else:  # reload
        steps = [(["/bin/launchctl", "bootout", target], False),
                 (["/bin/launchctl", "bootstrap", _domain(), installed], True)]

    for argv, decisive in steps:
        result = await asyncio.to_thread(runner, argv, capture_output=True, text=True)
        if decisive and result.returncode != 0:
            err = (result.stderr or "").strip() or result.returncode
            return _err(f"launchctl {argv[1]} failed: {err}")

    return web.json_response({"ok": True, "status": await _status(runner, label)})


def tail(path: Path, lines: int) -> str:
    """Last `lines` lines, read from the end.

    The launchd .out.log files grow without bound, so this seeks rather than
    reading the file into memory. `lines <= 0` returns "" outright -- with
    `lines == 0`, `text.splitlines()[-lines:]` would otherwise slice as
    `[0:]` and return everything read, defeating the whole point.
    """
    if lines <= 0:
        return ""
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    block, data = 64 * 1024, b""
    with open(path, "rb") as fh:
        while size > 0 and data.count(b"\n") <= lines:
            step = min(block, size)
            size -= step
            fh.seek(size)
            data = fh.read(step) + data
    text = data.decode("utf-8", "replace")
    return "\n".join(text.splitlines()[-lines:]) + ("\n" if text.endswith("\n") else "")


async def get_log(request: web.Request) -> web.Response:
    job = job_or_404(request)
    try:
        lines = max(0, min(int(request.query.get("lines", 200)), MAX_LOG_LINES))
    except ValueError:
        return _err("lines must be a number")
    return web.json_response({"files": [
        {"name": p.name, "text": tail(p, lines), "exists": p.exists()}
        for p in job["log_paths"]
    ]})


async def stream_log(request: web.Request) -> web.StreamResponse:
    """Server-sent events carrying whatever is appended to the primary log."""
    job = job_or_404(request)
    path = job["log_paths"][0]
    resp = web.StreamResponse(headers={
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
    })
    await resp.prepare(request)
    offset = path.stat().st_size if path.exists() else 0
    try:
        while True:
            await asyncio.sleep(1.0)
            transport = request.transport
            if transport is None or transport.is_closing():
                # Client is gone. Without this check we'd only notice on the
                # next failed write -- up to an hour away for a log that's
                # appended roughly hourly, leaving the task alive that long.
                break
            if not path.exists():
                continue
            size = path.stat().st_size
            if size < offset:  # truncated or rotated
                offset = 0
            if size > offset:
                with open(path, "rb") as fh:
                    fh.seek(offset)
                    chunk = fh.read(size - offset).decode("utf-8", "replace")
                offset = size
                for line in chunk.splitlines():
                    await resp.write(f"data: {line}\n\n".encode())
    except ConnectionResetError:
        pass
    except asyncio.CancelledError:
        # aiohttp cancels the request task on disconnect/shutdown; swallowing
        # this would be an anti-pattern -- let it propagate after the `with`
        # blocks above have already unwound the file handle.
        raise
    else:
        await resp.write_eof()
    return resp


async def get_outputs(request: web.Request) -> web.Response:
    job = job_or_404(request)
    directory = job["output_path"]
    if directory is None or not directory.is_dir():
        return web.json_response({"outputs": []})
    try:
        count = max(1, min(int(request.query.get("n", 6)), 50))
    except ValueError:
        return _err("n must be a number")
    files = [p for p in directory.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return web.json_response({"outputs": [
        {"name": p.name, "mtime": p.stat().st_mtime, "size": p.stat().st_size}
        for p in files[:count]
    ]})


async def get_output_file(request: web.Request) -> web.Response:
    job = job_or_404(request)
    directory = job["output_path"]
    name = request.match_info["name"]
    # Resolve and confirm containment: a name is a name, not a path.
    if directory is None or "/" in name or "\\" in name or name.startswith("."):
        return _err("no such output", 404)
    target = (directory / name).resolve()
    if not target.is_file() or directory.resolve() not in target.parents:
        return _err("no such output", 404)
    if target.suffix.lower() not in IMAGE_SUFFIXES:
        return _err("not an image", 404)
    return web.FileResponse(target)


async def index(request: web.Request) -> web.Response:
    return web.FileResponse(PANEL_DIR / "index.html")


def make_app(*, runner=subprocess.run, registry=None) -> web.Application:
    app = web.Application()
    app["runner"] = runner
    app["registry"] = registry if registry is not None else load_registry()
    app.add_routes([
        web.get("/", index),
        web.get("/api/jobs", get_jobs),
        web.get("/api/jobs/{job_id}/schema", get_schema),
        web.get("/api/jobs/{job_id}/config", get_config),
        web.put("/api/jobs/{job_id}/config", put_config),
        web.post("/api/jobs/{job_id}/preview", post_preview),
        web.get("/api/jobs/{job_id}/schedule", get_schedule),
        web.put("/api/jobs/{job_id}/schedule", put_schedule),
        web.post("/api/jobs/{job_id}/schedule/preview", preview_schedule),
        web.post("/api/jobs/{job_id}/action", post_action),
        web.get("/api/jobs/{job_id}/log", get_log),
        web.get("/api/jobs/{job_id}/log/stream", stream_log),
        web.get("/api/jobs/{job_id}/outputs", get_outputs),
        web.get("/api/jobs/{job_id}/outputs/{name}", get_output_file),
    ])
    app.router.add_static("/static/", PANEL_DIR)
    return app


def main() -> int:
    web.run_app(make_app(), host=HOST, port=PORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
