"""Install path: dual write, lint, reload, and rollback.

launchctl and plutil are injected as a fake runner, so these tests never touch
the real launchd domain.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/panel_install_test.py -v
"""
import shutil
import subprocess
from pathlib import Path

import pytest

import scripts.panel_sched as ps

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "launchd" / "com.binaryveritas.ideogram.plist"


class FakeRunner:
    """Records argv lists; fails whichever subcommand the test names."""

    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        failed = self.fail_on and self.fail_on in argv
        return subprocess.CompletedProcess(
            argv, 1 if failed else 0, stdout="", stderr="boom" if failed else ""
        )

    @property
    def subcommands(self):
        return [c[1] if c[0].endswith("launchctl") else c[0].split("/")[-1] for c in self.calls]


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "launchd"
    repo.mkdir()
    agents = tmp_path / "LaunchAgents"
    agents.mkdir()
    plist = repo / SRC.name
    shutil.copy2(SRC, plist)
    shutil.copy2(SRC, agents / SRC.name)
    monkeypatch.setattr(ps, "LAUNCH_AGENTS", agents)
    monkeypatch.setattr(ps, "PLIST_BACKUP_DIR", tmp_path / "backups")
    return {"plist": plist, "agents": agents, "original": SRC.read_text()}


def test_install_writes_both_copies(env):
    runner = FakeRunner()
    ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    repo_text = env["plist"].read_text()
    assert repo_text == (env["agents"] / SRC.name).read_text()
    assert "<integer>5</integer>" in repo_text and "<integer>7</integer>" in repo_text


def test_install_lints_before_it_reloads(env):
    runner = FakeRunner()
    ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert runner.subcommands == ["plutil", "bootout", "bootstrap"]


def test_install_backs_up_the_previous_plist(env):
    runner = FakeRunner()
    result = ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert Path(result["backup"]).read_text() == env["original"]


def test_a_failed_bootstrap_restores_both_copies_and_reloads(env):
    runner = FakeRunner(fail_on="bootstrap")
    with pytest.raises(ps.ScheduleError, match="restored"):
        ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert env["plist"].read_text() == env["original"]
    assert (env["agents"] / SRC.name).read_text() == env["original"]
    # The restored plist must be bootstrapped again — a failed edit may not
    # leave the job unloaded.
    assert runner.subcommands.count("bootstrap") == 2


def test_a_failed_lint_writes_nothing(env):
    runner = FakeRunner(fail_on="plutil")
    with pytest.raises(ps.ScheduleError):
        ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert env["plist"].read_text() == env["original"]
    assert "bootout" not in runner.subcommands


def test_an_invalid_model_never_reaches_the_disk(env):
    runner = FakeRunner()
    with pytest.raises(ps.ScheduleError):
        ps.install(env["plist"], {"mode": "daily_at", "time": "99:99"}, runner=runner)
    assert env["plist"].read_text() == env["original"]
    assert runner.calls == []


def test_install_never_uses_a_shell(env):
    runner = FakeRunner()
    ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert all(isinstance(c, list) for c in runner.calls)


def test_install_refuses_a_keepalive_plist(env, tmp_path):
    server = tmp_path / "launchd" / "com.binaryveritas.comfyui-server.plist"
    shutil.copy2(ROOT / "launchd" / server.name, server)
    runner = FakeRunner()
    with pytest.raises(ps.ScheduleError):
        ps.install(server, {"mode": "daily_at", "time": "03:00"}, runner=runner)
    assert runner.calls == []
