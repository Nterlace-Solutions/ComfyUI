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


def _subcommand(argv):
    """The meaningful command name out of an argv list, absolute path or not.

    install() pins its system binaries to absolute paths (/usr/bin/plutil,
    /bin/launchctl) deliberately -- it writes into ~/Library/LaunchAgents and
    reloads launchd jobs, so it must not resolve those through whatever PATH
    happens to be ambient. This helper mirrors that: match by basename, the
    same way FakeRunner.subcommands already did.
    """
    return argv[1] if argv[0].endswith("launchctl") else argv[0].split("/")[-1]


class FakeRunner:
    """Records argv lists; fails whichever subcommand the test names.

    By default only the FIRST call to the named subcommand fails. This models
    a schedule edit being rejected once and a subsequent retry -- such as
    install()'s own rollback re-bootstrap of the previous, known-good plist --
    succeeding. Pass fail_always=True for tests where the retry must also
    fail (e.g. verifying install()'s "job is now unloaded" error path).
    """

    def __init__(self, fail_on=None, fail_always=False):
        self.calls = []
        self.fail_on = fail_on
        self.fail_always = fail_always
        self._already_failed = False

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        matches = self.fail_on is not None and self.fail_on == _subcommand(argv)
        failed = matches and (self.fail_always or not self._already_failed)
        if failed:
            self._already_failed = True
        return subprocess.CompletedProcess(
            argv, 1 if failed else 0, stdout="", stderr="boom" if failed else ""
        )

    @property
    def subcommands(self):
        return [_subcommand(c) for c in self.calls]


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
    # Belt-and-suspenders: every test here injects a FakeRunner, so nothing
    # depends on this today, but Task 8 wires a second caller to install(),
    # and a future test that patches LAUNCH_AGENTS while forgetting runner=
    # would otherwise issue real launchctl bootout/bootstrap calls against
    # the real gui/<uid> domain -- i.e. a real com.binaryveritas.* job. Pin
    # the domain to an obviously-fake sentinel so a leaked call can't
    # address anything real.
    monkeypatch.setattr(ps, "_domain", lambda: "gui/TEST-SENTINEL-NOT-A-REAL-DOMAIN")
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


def test_install_uses_absolute_paths_for_system_binaries(env):
    """Pinning to /usr/bin/plutil and /bin/launchctl, not bare names resolved
    through the caller's PATH, is deliberate: install() writes into
    LaunchAgents and reloads launchd jobs, so it must not trust an ambient
    environment install() itself does not control."""
    runner = FakeRunner()
    ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert runner.calls[0][0] == "/usr/bin/plutil"
    assert all(c[0] == "/bin/launchctl" for c in runner.calls[1:])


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


def test_a_failed_rollback_leaves_the_job_unloaded_and_says_so(env):
    """If the retry bootstrap (the one reloading the RESTORED plist) also
    fails, install() must not claim the previous plist "has been restored
    and reloaded" -- that would be a lie, and the job would be sitting
    unloaded with nothing anywhere telling the user. It must say plainly
    that the job is unloaded, name the job, and point at the backup."""
    runner = FakeRunner(fail_on="bootstrap", fail_always=True)
    with pytest.raises(ps.ScheduleError, match="UNLOADED") as exc_info:
        ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    message = str(exc_info.value)
    assert "com.binaryveritas.ideogram" in message
    assert "jobctl" in message
    # The disk copies were still restored to the previous, known-good plist —
    # only the reload itself failed.
    assert env["plist"].read_text() == env["original"]
    assert (env["agents"] / SRC.name).read_text() == env["original"]
    assert runner.subcommands.count("bootstrap") == 2


def test_a_failed_restore_write_still_raises_the_loud_unloaded_error(env, monkeypatch):
    """If _write_both can't even get the restored plist back onto disk (e.g.
    a permissions problem), that must not escape as a bare OSError — it is
    still the "job is unloaded" case and must say so, not stop partway with
    an unrelated-looking traceback."""
    real_replace = ps.os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] > 2:  # let the forward write through; break the restore
            raise OSError("simulated disk failure")
        return real_replace(src, dst)

    monkeypatch.setattr(ps.os, "replace", flaky_replace)
    runner = FakeRunner(fail_on="bootstrap")
    with pytest.raises(ps.ScheduleError, match="UNLOADED") as exc_info:
        ps.install(env["plist"], {"mode": "daily_at", "time": "05:07"}, runner=runner)
    assert "restoring the previous plist to disk also failed" in str(exc_info.value)
    # There is nothing correct left to bootstrap once the disk write itself
    # failed, so the retry must never even be attempted.
    assert runner.subcommands.count("bootstrap") == 1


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
