"""Unit tests for scripts/jobcfg.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/jobcfg_test.py -v
"""
import json

import pytest

import scripts.jobcfg as jc

SCHEMA = {
    "fields": [
        {"key": "max_attempts", "type": "int", "min": 1, "max": 8, "default": 4},
        {"key": "denoise", "type": "float", "min": 0.0, "max": 1.0, "default": 0.25},
        {"key": "gemma", "type": "str", "default": "g.safetensors"},
        {"key": "subject_pool", "type": "list[str]", "min_items": 1, "default": ["a"]},
        {"key": "moods", "type": "multiselect", "options": ["calm", "retro"], "default": ["calm"]},
        {"key": "keep", "type": "bool", "default": False},
        {
            "key": "instruction",
            "type": "template",
            "placeholders": ["subject"],
            "default": "Draw {subject}.",
        },
    ]
}


def test_validate_accepts_values_in_range():
    assert jc.validate(SCHEMA, {"max_attempts": 6}) == {"max_attempts": 6}


def test_validate_rejects_int_above_max():
    with pytest.raises(jc.ConfigError, match="max_attempts"):
        jc.validate(SCHEMA, {"max_attempts": 99})


def test_validate_rejects_wrong_type():
    with pytest.raises(jc.ConfigError, match="max_attempts"):
        jc.validate(SCHEMA, {"max_attempts": "six"})


def test_validate_rejects_bool_as_int():
    """bool is a subclass of int in Python; a checkbox must not satisfy a number."""
    with pytest.raises(jc.ConfigError):
        jc.validate(SCHEMA, {"max_attempts": True})


def test_validate_rejects_unknown_key():
    with pytest.raises(jc.ConfigError, match="nonesuch"):
        jc.validate(SCHEMA, {"nonesuch": 1})


def test_validate_rejects_empty_list_when_min_items_set():
    with pytest.raises(jc.ConfigError, match="subject_pool"):
        jc.validate(SCHEMA, {"subject_pool": []})


def test_validate_rejects_multiselect_option_not_offered():
    with pytest.raises(jc.ConfigError, match="moods"):
        jc.validate(SCHEMA, {"moods": ["calm", "disco"]})


def test_validate_accepts_int_for_float_field():
    assert jc.validate(SCHEMA, {"denoise": 1}) == {"denoise": 1.0}


# --- the template type: the sharpest failure mode in the whole system --------

def test_template_accepts_doubled_braces_and_the_declared_placeholder():
    value = 'Output {{"k": "v"}} for {subject}.'
    assert jc.validate(SCHEMA, {"instruction": value}) == {"instruction": value}


def test_template_rejects_an_undoubled_json_example():
    """Regression name note: this is brace-BALANCED (one '{', one '}'), so it
    is rejected by the unknown-placeholder branch, not the unbalanced-brace
    branch below — string.Formatter parses `{"k": "v"}` as a replacement
    field named `"k"` (colon starts the format spec), which is simply not a
    declared placeholder. Kept because it is real, useful coverage of a
    likely authoring mistake; see test_template_rejects_a_genuinely_unbalanced_brace
    for the actual brace-parsing failure mode.
    """
    with pytest.raises(jc.ConfigError, match="instruction"):
        jc.validate(SCHEMA, {"instruction": 'Output {"k": "v"} for {subject}.'})


def test_template_rejects_a_genuinely_unbalanced_brace():
    """A dropped closing brace is the exact typo the design calls out as the
    likeliest one: it makes string.Formatter().parse raise ValueError, which
    _check_field re-raises as a ConfigError naming the brace problem.
    """
    with pytest.raises(jc.ConfigError, match="unbalanced brace"):
        jc.validate(SCHEMA, {"instruction": "Draw {subject"})


def test_template_rejects_an_undeclared_placeholder():
    with pytest.raises(jc.ConfigError, match="tone"):
        jc.validate(SCHEMA, {"instruction": "Draw {subject} in a {tone} mood."})


def test_template_rejects_a_missing_declared_placeholder():
    with pytest.raises(jc.ConfigError, match="subject"):
        jc.validate(SCHEMA, {"instruction": "Draw something nice."})


def test_template_survives_a_real_format_call():
    value = 'Output {{"k": "v"}} for {subject}.'
    cleaned = jc.validate(SCHEMA, {"instruction": value})
    assert cleaned["instruction"].format(subject="a lake") == 'Output {"k": "v"} for a lake.'


# --- load(): must never raise, whatever is on disk ---------------------------

def _write_job(tmp_path, monkeypatch, schema, config_text):
    job = tmp_path / "demo"
    job.mkdir()
    (job / "schema.json").write_text(json.dumps(schema))
    if config_text is not None:
        (job / "config.json").write_text(config_text)
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    return job


def test_load_returns_values_from_config(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 6}')
    assert jc.load("demo") == {"max_attempts": 6}


def test_load_returns_empty_when_config_absent(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, None)
    assert jc.load("demo") == {}


def test_load_returns_empty_on_malformed_json(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, "{not json")
    assert jc.load("demo") == {}


def test_load_returns_empty_on_invalid_utf8_bytes(tmp_path, monkeypatch):
    """One invalid byte in config.json must degrade to defaults, not raise.

    Path.read_text() raises UnicodeDecodeError for this, which is a ValueError
    subclass, not an OSError -- a bare `except (json.JSONDecodeError, OSError)`
    lets it straight through. All four drivers call load() at import time, so
    an unnoticed raise here means every scheduled run dies at startup.
    """
    job = tmp_path / "demo"
    job.mkdir()
    (job / "schema.json").write_text(json.dumps(SCHEMA))
    (job / "config.json").write_bytes(b'{"gemma": "\xff\xfe bad utf-8"}')
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    assert jc.load("demo") == {}


def test_load_schema_rejects_a_field_with_no_key(tmp_path, monkeypatch):
    """validate() indexes a field by `field["key"]` unconditionally; a schema
    field missing that entry must be caught here as a ConfigError, not left
    to surface as a bare KeyError the first time someone tries to save.
    """
    bad_schema = {"fields": [{"type": "str", "default": "x"}]}
    job = tmp_path / "demo"
    job.mkdir()
    (job / "schema.json").write_text(json.dumps(bad_schema))
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    with pytest.raises(jc.ConfigError, match="no 'key'"):
        jc.load_schema("demo")


def test_load_returns_empty_on_schema_violation(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 99}')
    assert jc.load("demo") == {}


def test_load_returns_empty_for_unknown_job(tmp_path, monkeypatch):
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    assert jc.load("no-such-job") == {}


def test_load_returns_empty_when_schema_is_a_directory(tmp_path, monkeypatch):
    """schema.json being a directory (bad deploy, stray mkdir, etc.) must not
    escape load() as a raw IsADirectoryError/PermissionError — those are
    OSError subclasses that read_text() raises, and load() must swallow them
    same as any other unreadable-schema case.
    """
    job = tmp_path / "demo"
    job.mkdir()
    (job / "schema.json").mkdir()
    (job / "config.json").write_text("{}")
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    assert jc.load("demo") == {}


def test_load_returns_empty_when_config_is_a_directory(tmp_path, monkeypatch):
    job = _write_job(tmp_path, monkeypatch, SCHEMA, None)
    (job / "config.json").mkdir()
    assert jc.load("demo") == {}


# --- save(): atomic, backed up ----------------------------------------------

def test_save_writes_and_reloads(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, "{}")
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")
    jc.save("demo", {"max_attempts": 7})
    assert jc.load("demo") == {"max_attempts": 7}


def test_save_rejects_invalid_without_writing(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 2}')
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")
    with pytest.raises(jc.ConfigError):
        jc.save("demo", {"max_attempts": 99})
    assert jc.load("demo") == {"max_attempts": 2}


def test_save_backs_up_the_previous_config(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 2}')
    backups = tmp_path / "backups"
    monkeypatch.setattr(jc, "BACKUP_DIR", backups)
    jc.save("demo", {"max_attempts": 7})
    saved = list(backups.glob("demo.*.json"))
    assert len(saved) == 1
    assert json.loads(saved[0].read_text()) == {"max_attempts": 2}


def test_save_leaves_no_temp_file_behind(tmp_path, monkeypatch):
    job = _write_job(tmp_path, monkeypatch, SCHEMA, "{}")
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")
    jc.save("demo", {"max_attempts": 7})
    assert sorted(p.name for p in job.iterdir()) == ["config.json", "schema.json"]


def test_save_leaves_no_temp_file_behind_when_replace_fails(tmp_path, monkeypatch):
    """A failed os.replace (disk full, cross-device, permissions, ...) must
    not orphan a `.json.tmp` next to config.json, and must not touch the
    config.json that was already there.
    """
    job = _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 2}')
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")

    def _boom(*_args, **_kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(jc.os, "replace", _boom)

    with pytest.raises(OSError):
        jc.save("demo", {"max_attempts": 7})

    assert sorted(p.name for p in job.iterdir()) == ["config.json", "schema.json"]
    assert json.loads((job / "config.json").read_text()) == {"max_attempts": 2}


def test_defaults_returns_every_field(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, "{}")
    d = jc.defaults("demo")
    assert d["max_attempts"] == 4
    assert d["moods"] == ["calm"]
