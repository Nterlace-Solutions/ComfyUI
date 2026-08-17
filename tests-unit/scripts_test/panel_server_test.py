"""Panel HTTP API tests via the aiohttp test client.

launchctl is faked, so nothing here touches the real launchd domain. The
preview tests monkeypatch `panel_preview.submit`/`fetch` so nothing here ever
touches the real ComfyUI server either -- it shares one queue with the user's
hourly poster job and 75-minute nightly render.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v
"""
import io
import json
import os
import subprocess
import urllib.error
from pathlib import Path

import pytest
import pytest_asyncio

import scripts.panel_preview as ppv
import scripts.panel_server as psrv

pytestmark = pytest.mark.asyncio

LAUNCHCTL_PRINT = """\
com.binaryveritas.ideogram = {
	state = running
	pid = 4242
	last exit code = 0
	program = /Users/nterlace/Apps/ComfyUI/venv/bin/python
}
"""


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        out = LAUNCHCTL_PRINT if "print" in argv else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")


class SelectiveFailRunner:
    """Like FakeRunner, but any argv containing one of `fail_on` returns nonzero.

    Used to reproduce the "bootout fails, bootstrap then succeeds" case a
    `reload` hits whenever the job was not already loaded — the ordinary
    situation someone clicking "reload" is in.
    """

    def __init__(self, fail_on: tuple[str, ...]):
        self.fail_on = fail_on
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        if any(word in argv for word in self.fail_on):
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="No such process")
        out = LAUNCHCTL_PRINT if "print" in argv else ""
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")


@pytest_asyncio.fixture
async def client(aiohttp_client):
    return await aiohttp_client(psrv.make_app(runner=FakeRunner()))


async def test_jobs_lists_all_five(client):
    body = await (await client.get("/api/jobs")).json()
    assert {j["id"] for j in body["jobs"]} == {
        "ideogram", "demotivator", "background", "gallery", "comfyui-server",
    }


async def test_jobs_includes_live_status_and_schedule(client):
    body = await (await client.get("/api/jobs")).json()
    job = next(j for j in body["jobs"] if j["id"] == "ideogram")
    assert job["status"]["loaded"] is True
    assert job["status"]["pid"] == 4242
    assert job["status"]["last_exit"] == 0
    assert job["schedule"] == {"mode": "daily_at", "time": "02:00"}


async def test_schema_endpoint_returns_fields(client):
    body = await (await client.get("/api/jobs/ideogram/schema")).json()
    assert any(f["key"] == "scene_instruction" for f in body["fields"])


async def test_schema_404s_for_a_non_editable_job(client):
    assert (await client.get("/api/jobs/gallery/schema")).status == 404


async def test_config_returns_values_and_defaults(client):
    body = await (await client.get("/api/jobs/ideogram/config")).json()
    assert body["values"] == {}
    assert body["defaults"]["max_attempts"] == 4


async def test_put_config_rejects_a_bad_value(client):
    resp = await client.put("/api/jobs/ideogram/config", json={"max_attempts": 99})
    assert resp.status == 400
    assert "max_attempts" in (await resp.json())["error"]


async def test_put_config_rejects_a_broken_template(client):
    resp = await client.put(
        "/api/jobs/ideogram/config",
        json={"scene_instruction": 'Bad {"json"} for {quote} {source} {subject}'},
    )
    assert resp.status == 400


async def test_put_config_saves_and_reads_back(aiohttp_client, monkeypatch, tmp_path):
    """A real PUT through the server, but the whole jobs/ tree it writes into
    is a temp dir -- the real jobs/ideogram/config.json (the live hourly
    poster job's config) is never touched. Mirrors
    test_put_schedule_success_writes_the_plist_and_backs_it_up below: this is
    the config-side seam, that one is the schedule-side seam.
    """
    import scripts.jobcfg as jc

    job_dir = tmp_path / "ideogram"
    job_dir.mkdir()
    real_schema = (psrv.ROOT / "jobs" / "ideogram" / "schema.json").read_text()
    (job_dir / "schema.json").write_text(real_schema)

    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")

    registry = {
        "ideogram": {
            "id": "ideogram",
            "label": "com.binaryveritas.ideogram",
            "title": "Binary Veritas",
            "plist_path": psrv.ROOT / "launchd" / "com.binaryveritas.ideogram.plist",
            "log_paths": [],
            "output_path": None,
            "editable": True,
            "schedule_editable": True,
        },
    }
    client = await aiohttp_client(psrv.make_app(runner=FakeRunner(), registry=registry))

    resp = await client.put("/api/jobs/ideogram/config", json={"max_attempts": 6})
    assert resp.status == 200
    body = await (await client.get("/api/jobs/ideogram/config")).json()
    assert body["values"] == {"max_attempts": 6}

    # Landed under the temp jobs/ tree, not the real one.
    assert json.loads((job_dir / "config.json").read_text()) == {"max_attempts": 6}


async def test_unknown_job_id_is_404(client):
    assert (await client.get("/api/jobs/nope/config")).status == 404


async def test_path_traversal_in_job_id_is_404(client):
    assert (await client.get("/api/jobs/..%2F..%2Fetc/config")).status == 404


async def test_index_is_served(client):
    resp = await client.get("/")
    assert resp.status == 200
    assert "text/html" in resp.headers["Content-Type"]


# --- preview -------------------------------------------------------------

async def test_preview_returns_the_prompt_and_parsed_scene(client, monkeypatch):
    monkeypatch.setattr(psrv, "PREVIEW_POLL_SECONDS", 0.01)
    monkeypatch.setattr(ppv, "submit", lambda graph, timeout=30: "pid-1")
    monkeypatch.setattr(
        ppv, "fetch",
        lambda pid, timeout=30: {"out": {"text": ['{"high_level_description": "a scene"}']}},
    )

    resp = await client.post("/api/jobs/ideogram/preview", json={})
    assert resp.status == 200
    body = await resp.json()
    assert body["parsed"] == {"high_level_description": "a scene"}
    assert body["text"] == '{"high_level_description": "a scene"}'
    assert isinstance(body["prompt"], str) and body["prompt"]


async def test_preview_404s_for_a_non_editable_job(client):
    resp = await client.post("/api/jobs/gallery/preview", json={})
    assert resp.status == 404


async def test_preview_400s_for_a_broken_template(client):
    resp = await client.post(
        "/api/jobs/ideogram/preview",
        json={"scene_instruction": "Draw {nonesuch}."},
    )
    assert resp.status == 400


async def test_preview_400s_for_a_non_json_body(client):
    resp = await client.post("/api/jobs/ideogram/preview", data="not json")
    assert resp.status == 400


async def test_preview_502s_when_comfyui_is_unreachable(client, monkeypatch):
    def boom(graph, timeout=30):
        raise OSError("Connection refused")

    monkeypatch.setattr(ppv, "submit", boom)
    resp = await client.post("/api/jobs/ideogram/preview", json={})
    assert resp.status == 502
    assert "not reachable" in (await resp.json())["error"]


async def test_preview_502s_when_comfyui_answers_with_an_http_error(client, monkeypatch):
    """A live-but-erroring ComfyUI must not be reported as unreachable.

    HTTPError is an OSError subclass, so this is exactly the case a naive
    `except OSError` conflates with a dead connection.
    """
    def boom(graph, timeout=30):
        raise urllib.error.HTTPError("http://127.0.0.1:8188/prompt", 400, "Bad Request",
                                     hdrs=None, fp=io.BytesIO(b"bad graph"))

    monkeypatch.setattr(ppv, "submit", boom)
    resp = await client.post("/api/jobs/ideogram/preview", json={})
    assert resp.status == 502
    error = (await resp.json())["error"]
    assert "HTTP 400" in error
    assert "bad graph" in error
    assert "not reachable" not in error


async def test_preview_502s_cleanly_for_a_non_json_comfyui_response(client, monkeypatch):
    """Simulates panel_preview.submit converting a JSONDecodeError into a
    RuntimeError -- the route must map that to a clean 502, not a bare 500."""
    def boom(graph, timeout=30):
        raise RuntimeError("ComfyUI's /prompt response was not valid JSON (...)")

    monkeypatch.setattr(ppv, "submit", boom)
    resp = await client.post("/api/jobs/ideogram/preview", json={})
    assert resp.status == 502
    assert "not valid JSON" in (await resp.json())["error"]


async def test_preview_504s_after_the_poll_window_expires(client, monkeypatch):
    monkeypatch.setattr(psrv, "PREVIEW_POLL_SECONDS", 0.01)
    monkeypatch.setattr(psrv, "PREVIEW_MAX_WAIT", 0.03)
    monkeypatch.setattr(ppv, "submit", lambda graph, timeout=30: "pid-1")
    monkeypatch.setattr(ppv, "fetch", lambda pid, timeout=30: None)

    resp = await client.post("/api/jobs/ideogram/preview", json={})
    assert resp.status == 504


# --- schedule ----------------------------------------------------------------

async def test_get_schedule_returns_the_parsed_model(client):
    body = await (await client.get("/api/jobs/demotivator/schedule")).json()
    assert body["schedule"]["mode"] == "hourly_at"
    assert body["schedule"]["pause"] == {"from": "20:00", "to": "01:30"}
    assert body["editable"] is True


async def test_get_schedule_marks_comfyui_server_read_only(client):
    body = await (await client.get("/api/jobs/comfyui-server/schedule")).json()
    assert body["schedule"]["mode"] == "keepalive"
    assert body["editable"] is False


async def test_get_schedule_includes_a_preview_of_the_generated_xml(client):
    body = await (await client.get("/api/jobs/demotivator/schedule")).json()
    assert "<key>StartCalendarInterval</key>" in body["preview"]


async def test_put_schedule_rejects_an_invalid_model(client):
    resp = await client.put("/api/jobs/ideogram/schedule",
                            json={"mode": "daily_at", "time": "99:99"})
    assert resp.status == 400


async def test_put_schedule_refuses_a_read_only_job(client):
    resp = await client.put("/api/jobs/comfyui-server/schedule",
                            json={"mode": "daily_at", "time": "03:00"})
    assert resp.status == 400


async def test_preview_endpoint_compiles_without_writing(client):
    """A dry compile so the UI can show the XML before the user commits."""
    resp = await client.post("/api/jobs/demotivator/schedule/preview",
                             json={"mode": "hourly_at", "minute": 45, "pause": None})
    body = await resp.json()
    assert body["preview"].count("<dict>") == 24


# --- actions -----------------------------------------------------------------

async def test_run_action_kickstarts(client):
    runner = client.app["runner"]
    resp = await client.post("/api/jobs/ideogram/action", json={"action": "run"})
    assert resp.status == 200
    assert ["/bin/launchctl", "kickstart", "-k",
            f"gui/{__import__('os').getuid()}/com.binaryveritas.ideogram"] in runner.calls


async def test_stop_action_boots_out(client):
    runner = client.app["runner"]
    await client.post("/api/jobs/ideogram/action", json={"action": "stop"})
    assert any("bootout" in c for c in runner.calls)


async def test_unknown_action_is_rejected(client):
    resp = await client.post("/api/jobs/ideogram/action", json={"action": "rm -rf /"})
    assert resp.status == 400


async def test_action_never_uses_a_shell(client):
    runner = client.app["runner"]
    await client.post("/api/jobs/ideogram/action", json={"action": "run"})
    assert all(isinstance(c, list) for c in runner.calls)


async def test_start_action_bootstraps(client):
    runner = client.app["runner"]
    resp = await client.post("/api/jobs/ideogram/action", json={"action": "start"})
    assert resp.status == 200
    assert any("bootstrap" in c for c in runner.calls)


async def test_reload_action_survives_a_failed_bootout(aiohttp_client):
    """The ordinary case: reloading a job that wasn't currently loaded.

    `bootout` on a not-loaded job returns nonzero. That must not fail the
    whole `reload` -- the following `bootstrap` is what actually determines
    whether the job ends up running.
    """
    runner = SelectiveFailRunner(fail_on=("bootout",))
    client = await aiohttp_client(psrv.make_app(runner=runner))

    resp = await client.post("/api/jobs/ideogram/action", json={"action": "reload"})
    assert resp.status == 200
    assert any("bootout" in c for c in runner.calls)
    assert any("bootstrap" in c for c in runner.calls)


async def test_start_action_reports_the_failing_command_by_name(aiohttp_client):
    runner = SelectiveFailRunner(fail_on=("bootstrap",))
    client = await aiohttp_client(psrv.make_app(runner=runner))

    resp = await client.post("/api/jobs/ideogram/action", json={"action": "start"})
    assert resp.status == 400
    assert "bootstrap" in (await resp.json())["error"]


# --- schedule: HTTP-level success path ----------------------------------------

async def test_put_schedule_success_writes_the_plist_and_backs_it_up(aiohttp_client, tmp_path, monkeypatch):
    """A real PUT through the server, but every filesystem write lands under
    tmp_path -- the real launchd/ and ~/Library/LaunchAgents are never touched.
    """
    import scripts.panel_sched as psched

    fake_launch_agents = tmp_path / "LaunchAgents"
    fake_launch_agents.mkdir()
    monkeypatch.setattr(psched, "LAUNCH_AGENTS", fake_launch_agents)
    monkeypatch.setattr(psched, "PLIST_BACKUP_DIR", tmp_path / "backups")

    real_plist = psrv.ROOT / "launchd" / "com.binaryveritas.ideogram.plist"
    tmp_plist = tmp_path / "com.binaryveritas.ideogram.plist"
    tmp_plist.write_bytes(real_plist.read_bytes())
    original_bytes = tmp_plist.read_bytes()

    registry = {
        "ideogram": {
            "id": "ideogram",
            "label": "com.binaryveritas.ideogram",
            "title": "Binary Veritas",
            "plist_path": tmp_plist,
            "log_paths": [],
            "output_path": None,
            "editable": True,
            "schedule_editable": True,
        },
    }
    client = await aiohttp_client(psrv.make_app(runner=FakeRunner(), registry=registry))

    resp = await client.put("/api/jobs/ideogram/schedule",
                            json={"mode": "daily_at", "time": "03:00"})
    assert resp.status == 200
    body = await resp.json()
    assert body["ok"] is True
    assert body["backup"]

    assert tmp_plist.read_bytes() != original_bytes
    assert "<integer>3</integer>" in tmp_plist.read_text()

    backup_path = Path(body["backup"])
    assert backup_path.exists()
    assert backup_path.read_bytes() == original_bytes

    # The installed copy the LaunchAgents seam points at was written too.
    assert (fake_launch_agents / "com.binaryveritas.ideogram.plist").read_bytes() == tmp_plist.read_bytes()


async def test_put_schedule_reports_an_unloaded_job_as_a_server_error(aiohttp_client, tmp_path, monkeypatch, capsys):
    """install() raises a distinct "UNLOADED:" ScheduleError when both the
    bootstrap of the new schedule AND the rollback bootstrap fail -- the job
    is left stopped. That must not look like an ordinary rejected-input 400:
    nothing else records it (logs/panel.err.log would otherwise stay empty),
    so it must be printed to stderr (launchd captures panel.err.log) and
    answered as a 500, distinct from every other schedule validation error.
    """
    import scripts.panel_sched as psched

    fake_launch_agents = tmp_path / "LaunchAgents"
    fake_launch_agents.mkdir()
    monkeypatch.setattr(psched, "LAUNCH_AGENTS", fake_launch_agents)
    monkeypatch.setattr(psched, "PLIST_BACKUP_DIR", tmp_path / "backups")

    real_plist = psrv.ROOT / "launchd" / "com.binaryveritas.ideogram.plist"
    tmp_plist = tmp_path / "com.binaryveritas.ideogram.plist"
    tmp_plist.write_bytes(real_plist.read_bytes())
    (fake_launch_agents / "com.binaryveritas.ideogram.plist").write_bytes(real_plist.read_bytes())

    registry = {
        "ideogram": {
            "id": "ideogram",
            "label": "com.binaryveritas.ideogram",
            "title": "Binary Veritas",
            "plist_path": tmp_plist,
            "log_paths": [],
            "output_path": None,
            "editable": True,
            "schedule_editable": True,
        },
    }
    # Every bootstrap call fails -- both the initial one and the rollback's
    # retry -- which is exactly install()'s "the job is now unloaded" case.
    runner = SelectiveFailRunner(fail_on=("bootstrap",))
    client = await aiohttp_client(psrv.make_app(runner=runner, registry=registry))

    resp = await client.put("/api/jobs/ideogram/schedule",
                            json={"mode": "daily_at", "time": "03:00"})
    assert resp.status == 500
    error = (await resp.json())["error"]
    assert "UNLOADED" in error
    assert "com.binaryveritas.ideogram" in error

    # And it left a trace on stderr, not just in the HTTP response a closed
    # tab never sees -- launchd redirects this into logs/panel.err.log.
    captured = capsys.readouterr()
    assert "UNLOADED" in captured.err


# --- logs and outputs --------------------------------------------------------

def test_tail_returns_the_last_n_lines(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("\n".join(f"line {i}" for i in range(500)) + "\n")
    out = psrv.tail(p, 10)
    assert out.splitlines()[0] == "line 490"
    assert out.splitlines()[-1] == "line 499"


def test_tail_handles_a_file_shorter_than_n(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("only\n")
    assert psrv.tail(p, 100) == "only\n"


def test_tail_handles_a_missing_file(tmp_path):
    assert psrv.tail(tmp_path / "nope.log", 10) == ""


def test_tail_reads_only_the_end_of_a_large_file(tmp_path):
    """The launchd .out.log files grow without bound; never slurp the whole file."""
    p = tmp_path / "big.log"
    p.write_text("x" * 5_000_000 + "\nlast line\n")
    assert psrv.tail(p, 1).strip() == "last line"


def test_tail_returns_empty_string_for_zero_lines(tmp_path):
    """`[-0:]` slices as `[0:]` -- the whole buffer -- so 0 needs an explicit guard."""
    p = tmp_path / "a.log"
    p.write_text("\n".join(f"line {i}" for i in range(50)) + "\n")
    assert psrv.tail(p, 0) == ""


def test_tail_returns_empty_string_for_a_negative_line_count(tmp_path):
    p = tmp_path / "a.log"
    p.write_text("\n".join(f"line {i}" for i in range(50)) + "\n")
    assert psrv.tail(p, -5) == ""


async def test_log_endpoint_returns_named_files(client):
    body = await (await client.get("/api/jobs/ideogram/log?lines=5")).json()
    assert [f["name"] for f in body["files"]] == [
        "binary_veritas.log", "launchd.out.log", "launchd.err.log",
    ]


async def test_log_endpoint_rejects_a_non_numeric_lines_value(client):
    resp = await client.get("/api/jobs/ideogram/log?lines=nope")
    assert resp.status == 400


async def test_log_endpoint_clamps_a_zero_lines_value_to_empty_text(client):
    body = await (await client.get("/api/jobs/ideogram/log?lines=0")).json()
    assert all(f["text"] == "" for f in body["files"])


async def test_log_endpoint_clamps_a_negative_lines_value_to_empty_text(client):
    body = await (await client.get("/api/jobs/ideogram/log?lines=-5")).json()
    assert all(f["text"] == "" for f in body["files"])


async def test_outputs_lists_newest_first(aiohttp_client, tmp_path):
    """Sorted by mtime descending -- not by filename.

    Names are deliberately non-alphabetical against age ("a.png" is newest,
    "c.png" is oldest) so a regression to sort-by-name would fail this.
    """
    out_dir = tmp_path / "outputs"
    out_dir.mkdir()
    base = 1_700_000_000
    for name, age in [("a.png", 0), ("b.png", 10), ("c.png", 20)]:
        f = out_dir / name
        f.write_bytes(b"x")
        os.utime(f, (base - age, base - age))

    registry = {"ideogram": {"output_path": out_dir}}
    client = await aiohttp_client(psrv.make_app(runner=FakeRunner(), registry=registry))

    body = await (await client.get("/api/jobs/ideogram/outputs?n=3")).json()
    assert [o["name"] for o in body["outputs"]] == ["a.png", "b.png", "c.png"]
    mtimes = [o["mtime"] for o in body["outputs"]]
    assert mtimes == sorted(mtimes, reverse=True)


async def test_outputs_lists_newest_first_smoke_on_the_real_output_dir(client):
    """Optional smoke test against the real, gitignored output directory.

    Skipped when it's absent so a fresh checkout never fails here -- the real
    coverage for "sorted by mtime, not by name" is the tmp_path test above.
    """
    real_dir = psrv.ROOT / "output" / "BinaryVeritas"
    if not real_dir.is_dir():
        pytest.skip("output/BinaryVeritas not present on this checkout")
    body = await (await client.get("/api/jobs/ideogram/outputs?n=3")).json()
    names = [o["name"] for o in body["outputs"]]
    assert len(names) <= 3
    mtimes = [o["mtime"] for o in body["outputs"]]
    assert mtimes == sorted(mtimes, reverse=True)


async def test_outputs_is_empty_for_a_job_without_an_output_dir(client):
    body = await (await client.get("/api/jobs/gallery/outputs")).json()
    assert body["outputs"] == []


async def test_outputs_rejects_a_non_numeric_n_value(client):
    resp = await client.get("/api/jobs/ideogram/outputs?n=nope")
    assert resp.status == 400


async def test_outputs_clamps_a_non_positive_n_to_at_least_one(client):
    body = await (await client.get("/api/jobs/ideogram/outputs?n=0")).json()
    assert len(body["outputs"]) <= 1


async def test_output_file_rejects_a_traversal_attempt(client):
    resp = await client.get("/api/jobs/ideogram/outputs/..%2F..%2F..%2Fetc%2Fpasswd")
    assert resp.status in (400, 404)


async def test_output_file_rejects_a_name_with_a_slash(client):
    assert (await client.get("/api/jobs/ideogram/outputs/sub%2Ffile.png")).status in (400, 404)
