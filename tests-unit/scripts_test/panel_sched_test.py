"""Schedule model tests, run against the five real plists in launchd/.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/panel_sched_test.py -v
"""
from pathlib import Path

import pytest

import scripts.panel_sched as ps

ROOT = Path(__file__).resolve().parents[2]
LAUNCHD = ROOT / "launchd"


def plist(name):
    return LAUNCHD / f"com.binaryveritas.{name}.plist"


def test_parses_a_single_daily_time():
    assert ps.parse(plist("ideogram")) == {"mode": "daily_at", "time": "02:00"}


def test_parses_the_background_nightly_time():
    assert ps.parse(plist("background")) == {"mode": "daily_at", "time": "21:00"}


def test_parses_the_demotivator_pause_window():
    """19 entries at :30, hours 1-19 — a pause window, not an arbitrary list."""
    assert ps.parse(plist("demotivator")) == {
        "mode": "hourly_at",
        "minute": 30,
        "pause": {"from": "20:00", "to": "01:30"},
    }


def test_parses_watch_paths():
    m = ps.parse(plist("gallery"))
    assert m["mode"] == "watch"
    assert m["paths"] == ["/Users/nterlace/Apps/ComfyUI/output/BinaryVeritas"]


def test_parses_keepalive():
    assert ps.parse(plist("comfyui-server")) == {"mode": "keepalive", "throttle": 30}


def test_parses_start_interval(tmp_path):
    p = tmp_path / "x.plist"
    p.write_text(_wrap("    <key>StartInterval</key>\n    <integer>3600</integer>"))
    assert ps.parse(p) == {"mode": "interval", "seconds": 3600}


def test_a_full_24_hour_array_is_hourly_with_no_pause(tmp_path):
    entries = "\n".join(
        f"        <dict><key>Hour</key><integer>{h}</integer>"
        f"<key>Minute</key><integer>15</integer></dict>"
        for h in range(24)
    )
    p = tmp_path / "x.plist"
    p.write_text(_wrap(
        f"    <key>StartCalendarInterval</key>\n    <array>\n{entries}\n    </array>"
    ))
    assert ps.parse(p) == {"mode": "hourly_at", "minute": 15, "pause": None}


def test_an_irregular_array_is_a_times_list(tmp_path):
    entries = (
        "        <dict><key>Hour</key><integer>2</integer>"
        "<key>Minute</key><integer>0</integer></dict>\n"
        "        <dict><key>Hour</key><integer>14</integer>"
        "<key>Minute</key><integer>45</integer></dict>"
    )
    p = tmp_path / "x.plist"
    p.write_text(_wrap(
        f"    <key>StartCalendarInterval</key>\n    <array>\n{entries}\n    </array>"
    ))
    assert ps.parse(p) == {"mode": "times", "times": ["02:00", "14:45"]}


def test_an_unmappable_trigger_is_reported_as_unknown(tmp_path):
    """Weekday scheduling has no mode; the panel must refuse rather than guess."""
    p = tmp_path / "x.plist"
    p.write_text(_wrap(
        "    <key>StartCalendarInterval</key>\n    <dict>\n"
        "        <key>Weekday</key>\n        <integer>3</integer>\n"
        "        <key>Hour</key>\n        <integer>9</integer>\n"
        "    </dict>"
    ))
    assert ps.parse(p)["mode"] == "unknown"


def test_a_plist_with_no_trigger_at_all_is_unknown(tmp_path):
    p = tmp_path / "x.plist"
    p.write_text(_wrap("    <key>RunAtLoad</key>\n    <true/>"))
    assert ps.parse(p)["mode"] == "unknown"


def test_a_non_contiguous_gap_falls_through_to_times(tmp_path):
    """Two separate gaps must not be mistaken for one pause window.

    Inventing a pause that was never in the plist would silently change when
    an unattended job runs, so a non-contiguous set of missing hours must
    fall through to an explicit times list instead.
    """
    entries = "\n".join(
        f"        <dict><key>Hour</key><integer>{h}</integer>"
        f"<key>Minute</key><integer>0</integer></dict>"
        for h in (2, 5, 9, 14)
    )
    p = tmp_path / "x.plist"
    p.write_text(_wrap(
        f"    <key>StartCalendarInterval</key>\n    <array>\n{entries}\n    </array>"
    ))
    assert ps.parse(p) == {
        "mode": "times",
        "times": ["02:00", "05:00", "09:00", "14:00"],
    }


@pytest.mark.parametrize(
    "body",
    [
        "    <key>StartInterval</key>\n    <string>soon</string>",
        (
            "    <key>StartCalendarInterval</key>\n    <dict>\n"
            "        <key>Hour</key>\n        <string>two</string>\n"
            "        <key>Minute</key>\n        <integer>0</integer>\n"
            "    </dict>"
        ),
        "    <key>StartCalendarInterval</key>\n    <integer>5</integer>",
        "    <key>WatchPaths</key>\n    <integer>5</integer>",
    ],
    ids=[
        "start-interval-non-numeric",
        "hour-non-numeric",
        "calendar-interval-wrong-type",
        "watch-paths-non-iterable",
    ],
)
def test_wrong_typed_trigger_values_degrade_to_unknown(tmp_path, body):
    """A hand-edited plist with a wrong-typed value must not crash the panel.

    /api/jobs calls parse() for every job on every page load; one bad value
    must report as unknown for that job, not take down the whole list.
    """
    p = tmp_path / "x.plist"
    p.write_text(_wrap(body))
    assert ps.parse(p)["mode"] == "unknown"


def _wrap(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n<dict>\n'
        "    <key>Label</key>\n    <string>com.test.x</string>\n"
        f"{body}\n"
        "</dict>\n</plist>\n"
    )
