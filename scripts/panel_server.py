#!/usr/bin/env python3
"""Control panel for the scheduled ComfyUI jobs.

Serves panel/ plus a JSON API on 127.0.0.1:8199. It writes plists and runs
launchctl, so it is unauthenticated ONLY because it is unreachable off-host.
Never bind 0.0.0.0.

aiohttp is used because ComfyUI already depends on it; nothing new is installed.
"""
import json
import os
import re
import subprocess
from pathlib import Path

from aiohttp import web

from scripts import jobcfg, panel_sched

ROOT = Path(__file__).resolve().parent.parent
PANEL_DIR = ROOT / "panel"
REGISTRY_PATH = ROOT / "jobs" / "registry.json"

HOST = "127.0.0.1"  # never 0.0.0.0 — see the module docstring
PORT = 8199

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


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


def _status(runner, label: str) -> dict:
    """Parse `launchctl print` for one job."""
    domain = f"gui/{os.getuid()}"
    proc = runner(["/bin/launchctl", "print", f"{domain}/{label}"],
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
            "status": _status(runner, job["label"]),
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


async def index(request: web.Request) -> web.Response:
    return web.FileResponse(PANEL_DIR / "index.html")


def make_app(*, runner=subprocess.run) -> web.Application:
    app = web.Application()
    app["runner"] = runner
    app["registry"] = load_registry()
    app.add_routes([
        web.get("/", index),
        web.get("/api/jobs", get_jobs),
        web.get("/api/jobs/{job_id}/schema", get_schema),
        web.get("/api/jobs/{job_id}/config", get_config),
        web.put("/api/jobs/{job_id}/config", put_config),
    ])
    app.router.add_static("/static/", PANEL_DIR)
    return app


def main() -> int:
    web.run_app(make_app(), host=HOST, port=PORT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
