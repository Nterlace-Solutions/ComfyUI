#!/usr/bin/env python3
"""launchd schedule <-> a small editable model.

Reading uses plistlib. Writing does NOT: a plistlib round-trip drops XML
comments, and several of these plists carry comments explaining why they are
shaped the way they are (the demotivator pause window that keeps z-image in RAM
during the nightly background render, the deliberate absence of RunAtLoad). The
writer in this module therefore splices the trigger block in as text and leaves
every other byte alone.
"""
import plistlib
from pathlib import Path

TRIGGER_KEYS = ("StartInterval", "StartCalendarInterval", "WatchPaths")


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
    """Half-open [from, to). Wraps past midnight when from > to."""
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
