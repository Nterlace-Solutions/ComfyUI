#!/usr/bin/env python3
"""launchd schedule <-> a small editable model.

Reading uses plistlib. Writing does NOT: a plistlib round-trip drops XML
comments, and several of these plists carry comments explaining why they are
shaped the way they are (the demotivator pause window that keeps z-image in RAM
during the nightly background render, the deliberate absence of RunAtLoad). The
writer in this module therefore splices the trigger block in as text and leaves
every other byte alone.
"""
import os
import plistlib
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

TRIGGER_KEYS = ("StartInterval", "StartCalendarInterval", "WatchPaths")
ROOT_DIR = Path(__file__).resolve().parent.parent


class ScheduleError(ValueError):
    """A schedule model or plist could not be handled. Message is user-facing."""


def _hhmm(hour: int, minute: int) -> str:
    return f"{hour:02d}:{minute:02d}"


def _parse_hhmm(value: str) -> tuple[int, int]:
    try:
        h, m = value.split(":")
        hour, minute = int(h), int(m)
    except (ValueError, AttributeError) as e:
        raise ScheduleError(f"{value!r} is not a HH:MM time") from e
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ScheduleError(f"{value!r} is not a valid time of day")
    return hour, minute


def _minutes(value: str) -> int:
    hour, minute = _parse_hhmm(value)
    return hour * 60 + minute


def _in_pause(hour: int, minute: int, pause: dict) -> bool:
    """Half-open [from, to). Wraps past midnight when from > to.

    Deliberately treats from == to as an EMPTY window (excludes nothing), the
    ordinary half-open-interval reading. _hours_for special-cases from == to
    itself, before ever calling this, to reject it as a degenerate pause that
    would swallow every hour. Do not "harmonise" the two by changing this
    function to treat from == to as the full day instead -- parse() can never
    produce from == to, so nothing here exercises that path against a real
    plist, but a future edit could still make the two disagree in a way that
    is reachable.
    """
    at = hour * 60 + minute
    start, end = _minutes(pause["from"]), _minutes(pause["to"])
    if start <= end:
        return start <= at < end
    return at >= start or at < end


def _entry_time(entry: dict) -> tuple[int, int]:
    """A calendar entry that is only Hour+Minute. Anything else is unmappable."""
    if set(entry) - {"Hour", "Minute"}:
        raise ScheduleError(f"unsupported calendar keys: {sorted(set(entry) - {'Hour', 'Minute'})}")
    if "Hour" not in entry or "Minute" not in entry:
        raise ScheduleError("calendar entry needs both Hour and Minute")
    return int(entry["Hour"]), int(entry["Minute"])


def _model_from_calendar(value) -> dict:
    if isinstance(value, dict):
        hour, minute = _entry_time(value)
        return {"mode": "daily_at", "time": _hhmm(hour, minute)}

    times = [_entry_time(e) for e in value]
    minutes = {m for _, m in times}
    hours = sorted(h for h, _ in times)

    # One shared minute and no repeated hour: an hourly schedule, possibly with
    # a contiguous pause window carved out of it.
    if len(minutes) == 1 and len(hours) == len(set(hours)):
        minute = minutes.pop()
        if len(hours) == 24:
            return {"mode": "hourly_at", "minute": minute, "pause": None}
        missing = sorted(set(range(24)) - set(hours))
        pause = _pause_from_missing_hours(missing, minute)
        if pause:
            return {"mode": "hourly_at", "minute": minute, "pause": pause}

    return {"mode": "times", "times": [_hhmm(h, m) for h, m in sorted(times)]}


def _pause_from_missing_hours(missing: list[int], minute: int) -> dict | None:
    """Turn a contiguous run of skipped hours back into a from/to window.

    The window is half-open on [from, to): the first skipped hour starts it at
    :00, and the first hour that runs again ends it at that hour's own minute.
    Demotivator skips 20,21,22,23,0 at minute 30 -> 20:00 to 01:30.
    """
    if not missing:
        return None
    ordered = sorted(missing)
    # Rotate so a run wrapping past midnight becomes contiguous.
    for start_at in range(len(ordered)):
        run = [ordered[(start_at + i) % len(ordered)] for i in range(len(ordered))]
        if all((run[i] + 1) % 24 == run[i + 1] for i in range(len(run) - 1)):
            first, last = run[0], run[-1]
            return {"from": _hhmm(first, 0), "to": _hhmm((last + 1) % 24, minute)}
    return None


def parse(path: Path) -> dict:
    """Read a plist into a schedule model. Never raises on a real plist file."""
    try:
        data = plistlib.loads(Path(path).read_bytes())
    except Exception as e:
        return {"mode": "unknown", "raw": f"could not read {path}: {e}"}

    try:
        if "StartInterval" in data:
            return {"mode": "interval", "seconds": int(data["StartInterval"])}
        if "StartCalendarInterval" in data:
            return _model_from_calendar(data["StartCalendarInterval"])
        if "WatchPaths" in data:
            return {"mode": "watch", "paths": [str(p) for p in data["WatchPaths"]]}
        if data.get("KeepAlive"):
            throttle = data.get("ThrottleInterval")
            return {"mode": "keepalive", "throttle": int(throttle) if throttle else None}
    except (ScheduleError, ValueError, TypeError) as e:
        return {"mode": "unknown", "raw": str(e)}

    return {"mode": "unknown", "raw": "no recognised trigger key"}


def validate_model(model: dict) -> dict:
    """Check a model before anything is written. Raises ScheduleError."""
    if not isinstance(model, dict):
        raise ScheduleError("schedule must be an object")
    mode = model.get("mode")

    if mode == "interval":
        seconds = model.get("seconds")
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < 60:
            raise ScheduleError("interval seconds must be a whole number >= 60")
        return model

    if mode == "daily_at":
        _parse_hhmm(model.get("time"))
        return model

    if mode == "times":
        times = model.get("times")
        if not isinstance(times, list) or not times:
            raise ScheduleError("give at least one time")
        for t in times:
            _parse_hhmm(t)
        if len(set(times)) != len(times):
            raise ScheduleError("duplicate times")
        return model

    if mode == "hourly_at":
        minute = model.get("minute")
        if not isinstance(minute, int) or isinstance(minute, bool) or not 0 <= minute <= 59:
            raise ScheduleError("minute must be between 0 and 59")
        pause = model.get("pause")
        if pause is not None:
            _parse_hhmm(pause.get("from"))
            _parse_hhmm(pause.get("to"))
            if not _hours_for(model):
                raise ScheduleError("that pause window means the job would never run")
        return model

    if mode == "watch":
        paths = model.get("paths")
        if not isinstance(paths, list) or not paths:
            raise ScheduleError("give at least one path to watch")
        for p in paths:
            if not isinstance(p, str) or not p.startswith("/"):
                raise ScheduleError(f"{p!r} is not an absolute path")
            if not Path(p).exists():
                raise ScheduleError(f"{p} does not exist")
        return model

    raise ScheduleError(f"cannot edit a {mode!r} schedule")


def _hours_for(model: dict) -> list[int]:
    """Hours an hourly_at model actually fires on, after its pause window.

    A pause whose from/to are the same instant is degenerate under _in_pause's
    half-open [from, to) contract, which treats it as an empty window that
    excludes nothing -- silently making the "pause" a no-op. This function
    special-cases it as the opposite instead: swallowing the whole day, so
    validate_model can reject it outright rather than silently accepting a
    schedule the user almost certainly did not mean. See the note on
    _in_pause: parse() can never hand this function a from == to pause (so
    the disagreement is unreachable from a real plist today), but this
    special case must stay ahead of the call to _in_pause below, not folded
    into it.
    """
    minute, pause = model["minute"], model.get("pause")
    if not pause:
        return list(range(24))
    if _minutes(pause["from"]) == _minutes(pause["to"]):
        return []
    return [h for h in range(24) if not _in_pause(h, minute, pause)]


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _times_of(model: dict) -> list[tuple[int, int]]:
    if model["mode"] == "daily_at":
        return [_parse_hhmm(model["time"])]
    if model["mode"] == "times":
        return sorted(_parse_hhmm(t) for t in model["times"])
    return [(h, model["minute"]) for h in _hours_for(model)]


def render_trigger(model: dict, indent: str = "    ") -> str:
    """The trigger's key line plus its value element. No trailing newline.

    Formatting deliberately reproduces what the existing plists already use, so
    re-rendering an unedited schedule is a no-op:
      - a single time  -> a multi-line <dict>
      - several times  -> an <array> with one compact <dict> per line
      - watch paths    -> an <array> with one <string> per line
    """
    validate_model(model)
    inner = indent + "    "

    if model["mode"] == "interval":
        return (f"{indent}<key>StartInterval</key>\n"
                f"{indent}<integer>{model['seconds']}</integer>")

    if model["mode"] == "watch":
        lines = [f"{inner}<string>{_escape(p)}</string>" for p in model["paths"]]
        body = "\n".join(lines)
        return (f"{indent}<key>WatchPaths</key>\n"
                f"{indent}<array>\n{body}\n{indent}</array>")

    times = _times_of(model)
    if len(times) == 1:
        hour, minute = times[0]
        return (
            f"{indent}<key>StartCalendarInterval</key>\n"
            f"{indent}<dict>\n"
            f"{inner}<key>Hour</key>\n{inner}<integer>{hour}</integer>\n"
            f"{inner}<key>Minute</key>\n{inner}<integer>{minute}</integer>\n"
            f"{indent}</dict>"
        )

    entries = "\n".join(
        f"{inner}<dict><key>Hour</key><integer>{h}</integer>"
        f"<key>Minute</key><integer>{m}</integer></dict>"
        for h, m in times
    )
    return (f"{indent}<key>StartCalendarInterval</key>\n"
            f"{indent}<array>\n{entries}\n{indent}</array>")


def _find_open_tag(text: str, tag: str, start: int) -> int:
    """Like text.find(f"<{tag}", start), but only a real tag boundary counts.

    A bare substring search for "<dict" also matches inside "<dictator>", and
    no standard plist tag happens to be a prefix of another today -- but that
    is luck, not a guarantee. Require the character after the candidate to
    actually end the tag name (whitespace, ">", or the "/" of a self-closing
    tag), never continue it.
    """
    open_tag = f"<{tag}"
    at = start
    while True:
        at = text.find(open_tag, at)
        if at == -1:
            return -1
        after = text[at + len(open_tag):at + len(open_tag) + 1]
        if after == "" or after in " \t\n>/":
            return at
        at += 1


def _element_end(text: str, pos: int) -> int:
    """Index just past the element starting at `pos`. Handles nesting."""
    if text[pos] != "<":
        raise ScheduleError("expected an XML element")
    close = text.index(">", pos)
    tag = text[pos + 1:close].split()[0]
    if text[close - 1] == "/":  # <true/>
        return close + 1
    depth, cursor = 1, close + 1
    open_tag, close_tag = f"<{tag}", f"</{tag}>"
    while depth:
        nxt_open = _find_open_tag(text, tag, cursor)
        nxt_close = text.find(close_tag, cursor)
        if nxt_close == -1:
            raise ScheduleError(f"unterminated <{tag}> in plist")
        if nxt_open != -1 and nxt_open < nxt_close:
            depth += 1
            cursor = nxt_open + len(open_tag)
        else:
            depth -= 1
            cursor = nxt_close + len(close_tag)
    return cursor


def _trigger_span(text: str) -> tuple[int, int, str]:
    """(start, end, indent) of the existing trigger block."""
    for key in TRIGGER_KEYS:
        marker = f"<key>{key}</key>"
        at = text.find(marker)
        if at == -1:
            continue
        line_start = text.rfind("\n", 0, at) + 1
        indent = text[line_start:at]
        value_at = text.index("<", at + len(marker))
        return line_start, _element_end(text, value_at), indent
    raise ScheduleError(
        "this job has no editable trigger (it is KeepAlive or RunAtLoad only)"
    )


def splice(text: str, model: dict) -> str:
    """Replace the trigger block in plist text, leaving every other byte alone."""
    start, end, indent = _trigger_span(text)
    return text[:start] + render_trigger(model, indent) + text[end:]


LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
PLIST_BACKUP_DIR = ROOT_DIR / "logs" / "panel" / "plist-backups"


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _write_both(repo_plist: Path, text: str) -> None:
    """Write the repo copy and the installed copy atomically, in that order."""
    for target in (repo_plist, LAUNCH_AGENTS / repo_plist.name):
        tmp = target.with_suffix(".plist.tmp")
        tmp.write_text(text)
        os.replace(tmp, target)


def install(repo_plist: Path, model: dict, *, runner=subprocess.run) -> dict:
    """Apply a schedule: validate, splice, lint, back up, write both, reload.

    A failed bootstrap restores the previous plist to both paths and bootstraps
    it again — a rejected edit must never leave a job unloaded.
    """
    repo_plist = Path(repo_plist)
    original = repo_plist.read_text()
    label = repo_plist.stem

    # Both raise before anything touches the disk.
    validate_model(model)
    updated = splice(original, model)

    staging = repo_plist.with_suffix(".plist.check")
    staging.write_text(updated)
    try:
        lint = runner(["/usr/bin/plutil", "-lint", str(staging)],
                      capture_output=True, text=True)
        if lint.returncode != 0:
            raise ScheduleError(f"generated plist is invalid: {lint.stdout or lint.stderr}")
    finally:
        staging.unlink(missing_ok=True)

    PLIST_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = PLIST_BACKUP_DIR / f"{label}.{stamp}.plist"
    shutil.copy2(repo_plist, backup)

    _write_both(repo_plist, updated)

    installed = LAUNCH_AGENTS / repo_plist.name
    runner(["/bin/launchctl", "bootout", f"{_domain()}/{label}"],
           capture_output=True, text=True)  # not loaded is fine
    boot = runner(["/bin/launchctl", "bootstrap", _domain(), str(installed)],
                  capture_output=True, text=True)
    if boot.returncode != 0:
        boot_error = boot.stderr.strip() or str(boot.returncode)

        try:
            _write_both(repo_plist, original)
        except OSError as e:
            raise ScheduleError(
                f"UNLOADED: launchctl rejected the new schedule for {label!r} "
                f"({boot_error}), and restoring the previous plist to disk also "
                f"failed ({e}). The job is NOT currently loaded. Restore it "
                f"manually from the backup at {backup} and reload it with "
                f"scripts/jobctl.sh."
            ) from e

        restore = runner(["/bin/launchctl", "bootstrap", _domain(), str(installed)],
                         capture_output=True, text=True)
        if restore.returncode != 0:
            restore_error = restore.stderr.strip() or str(restore.returncode)
            raise ScheduleError(
                f"UNLOADED: launchctl rejected the new schedule for {label!r} "
                f"({boot_error}), and restoring it also failed ({restore_error}). "
                f"The job is NOT currently loaded. Restore it manually from the "
                f"backup at {backup} and reload it with scripts/jobctl.sh."
            )

        raise ScheduleError(
            f"launchctl rejected the new schedule ({boot_error}); "
            f"the previous plist has been restored and reloaded"
        )

    return {"ok": True, "backup": str(backup)}
