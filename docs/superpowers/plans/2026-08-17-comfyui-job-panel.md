# ComfyUI Job Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One loopback-only web panel that owns the prompt, settings, and schedule of every scheduled ComfyUI job on this Mac.

**Architecture:** A standalone aiohttp server on `127.0.0.1:8199`, run by its own launchd agent, serving a no-build-step vanilla front end plus a JSON API. Job settings move out of Python constants into per-job `schema.json` + `config.json`, which the drivers read with their existing literals as fallbacks. Schedules are edited as a small mode model that compiles to a launchd trigger block and is spliced into the plist as text, preserving XML comments.

**Tech Stack:** Python 3, aiohttp (already in `venv` as a ComfyUI dependency — add nothing), `plistlib`, `plutil`, `launchctl`, pytest, vanilla HTML/CSS/JS.

**Spec:** `docs/superpowers/specs/2026-08-17-comfyui-job-panel-design.md`

## Global Constraints

- **Bind `127.0.0.1` only, never `0.0.0.0`.** The panel writes `~/Library/LaunchAgents` and runs `launchctl`. It is unauthenticated only because it is unreachable off-host.
- **No new pip dependencies.** aiohttp is present; flask, fastapi, uvicorn, and starlette are not, and must not be added.
- **No shell.** Every subprocess is a fixed argv list via `asyncio.create_subprocess_exec` / `subprocess.run(list)`. Never `shell=True`, never string interpolation into a command.
- **`jobcfg.load()` never raises.** Missing file, bad JSON, schema violation — all return `{}` and log. Drivers keep their literal defaults as the second argument to every `CFG.get`.
- **Job ids are allowlisted** against `jobs/registry.json` before any path is built.
- **Run everything from the ComfyUI root**, so `pytest.ini`'s `pythonpath = .` makes `scripts` importable. Tests live at `tests-unit/scripts_test/<name>_test.py` and are run with `venv/bin/pytest`.
- **Python target 3.12+** (repo CI is 3.12; this Mac runs 3.14). `X | None` unions are fine.
- Repo lint is `ruff check .` — must pass before every commit.

---

### Task 1: `jobcfg` — schema validation and config load/save

The foundation everything else imports. `load()` is called by the three drivers; `validate()`/`save()` only by the server.

**Files:**
- Create: `scripts/jobcfg.py`
- Test: `tests-unit/scripts_test/jobcfg_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `jobcfg.load(job_id: str) -> dict` — validated values, `{}` on any failure, never raises
  - `jobcfg.load_schema(job_id: str) -> dict` — raises `ConfigError` if missing/malformed
  - `jobcfg.validate(schema: dict, values: dict) -> dict` — returns cleaned values, raises `ConfigError`
  - `jobcfg.save(job_id: str, values: dict) -> Path` — validates, backs up, atomic write
  - `jobcfg.ConfigError(ValueError)`
  - Field types: `str`, `text`, `template`, `int`, `float`, `bool`, `list[str]`, `multiselect`

- [ ] **Step 1: Write the failing tests**

Create `tests-unit/scripts_test/jobcfg_test.py`:

```python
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


def test_template_rejects_a_lone_brace():
    """A single brace inside the embedded JSON example is the likeliest typo."""
    with pytest.raises(jc.ConfigError, match="instruction"):
        jc.validate(SCHEMA, {"instruction": 'Output {"k": "v"} for {subject}.'})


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


def test_load_returns_empty_on_schema_violation(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, '{"max_attempts": 99}')
    assert jc.load("demo") == {}


def test_load_returns_empty_for_unknown_job(tmp_path, monkeypatch):
    monkeypatch.setattr(jc, "JOBS_DIR", tmp_path)
    assert jc.load("no-such-job") == {}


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


def test_defaults_returns_every_field(tmp_path, monkeypatch):
    _write_job(tmp_path, monkeypatch, SCHEMA, "{}")
    d = jc.defaults("demo")
    assert d["max_attempts"] == 4
    assert d["moods"] == ["calm"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/jobcfg_test.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'scripts.jobcfg'`.

- [ ] **Step 3: Write the implementation**

Create `scripts/jobcfg.py`:

```python
#!/usr/bin/env python3
"""Per-job configuration for the scheduled ComfyUI generators.

Each job owns `jobs/<id>/schema.json` (what is editable) and
`jobs/<id>/config.json` (what has been changed from the driver's own default).
Only non-default keys are stored, so a deleted config file means "everything
default".

`load()` is the driver-facing entry point and NEVER raises: a missing,
unparseable, or schema-violating config leaves the job running on the literal
defaults already written into its source. The panel being broken must not be
able to break a render job.
"""
import json
import os
import shutil
import string
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS_DIR = ROOT / "jobs"
BACKUP_DIR = ROOT / "logs" / "panel" / "config-backups"

# Field types a schema may declare. `template` is a str.format string and gets
# placeholder checking; `text` is a plain multi-line string with none.
FIELD_TYPES = {"str", "text", "template", "int", "float", "bool", "list[str]", "multiselect"}


class ConfigError(ValueError):
    """A schema or a set of values did not validate. Message names the field."""


def _warn(msg: str) -> None:
    print(f"jobcfg: {msg}", file=sys.stderr)  # noqa: T201 - launchd captures stderr


def _job_dir(job_id: str) -> Path:
    # Defence in depth: the server allowlists ids too, but jobcfg is imported by
    # the drivers and must never be talked into walking out of jobs/.
    if not job_id or "/" in job_id or "\\" in job_id or job_id.startswith("."):
        raise ConfigError(f"bad job id {job_id!r}")
    return JOBS_DIR / job_id


def load_schema(job_id: str) -> dict:
    path = _job_dir(job_id) / "schema.json"
    try:
        schema = json.loads(path.read_text())
    except FileNotFoundError as e:
        raise ConfigError(f"no schema for job {job_id!r}") from e
    except json.JSONDecodeError as e:
        raise ConfigError(f"schema for {job_id!r} is not valid JSON: {e}") from e
    fields = schema.get("fields")
    if not isinstance(fields, list):
        raise ConfigError(f"schema for {job_id!r} has no 'fields' list")
    for f in fields:
        if f.get("type") not in FIELD_TYPES:
            raise ConfigError(f"field {f.get('key')!r} has unknown type {f.get('type')!r}")
    return schema


def _placeholders(value: str) -> set[str]:
    """Field names used by a str.format template.

    string.Formatter().parse resolves `{{`/`}}` escapes, so the embedded JSON
    examples in the instruction strings do not register as placeholders. It
    raises ValueError on an unbalanced brace, which is exactly the typo we want
    to catch before it reaches a scheduled run.
    """
    return {name for _, name, _, _ in string.Formatter().parse(value) if name}


def _check_field(field: dict, value):
    key = field["key"]
    ftype = field["type"]

    if ftype in ("str", "text"):
        if not isinstance(value, str):
            raise ConfigError(f"{key}: expected a string")
        return value

    if ftype == "template":
        if not isinstance(value, str):
            raise ConfigError(f"{key}: expected a string")
        declared = set(field.get("placeholders", []))
        try:
            used = _placeholders(value)
        except ValueError as e:
            raise ConfigError(
                f"{key}: unbalanced brace ({e}). Literal braces must be doubled, "
                f'as in {{{{"key": "value"}}}}.'
            ) from e
        unknown = used - declared
        if unknown:
            raise ConfigError(
                f"{key}: unknown placeholder(s) {sorted(unknown)}; "
                f"this job only supplies {sorted(declared)}"
            )
        missing = declared - used
        if missing:
            raise ConfigError(f"{key}: missing required placeholder(s) {sorted(missing)}")
        return value

    if ftype == "bool":
        if not isinstance(value, bool):
            raise ConfigError(f"{key}: expected true or false")
        return value

    if ftype in ("int", "float"):
        # bool is a subclass of int; a checkbox must not satisfy a number field.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{key}: expected a number")
        if ftype == "int" and not isinstance(value, int):
            raise ConfigError(f"{key}: expected a whole number")
        value = float(value) if ftype == "float" else value
        lo, hi = field.get("min"), field.get("max")
        if lo is not None and value < lo:
            raise ConfigError(f"{key}: {value} is below the minimum {lo}")
        if hi is not None and value > hi:
            raise ConfigError(f"{key}: {value} is above the maximum {hi}")
        return value

    if ftype == "list[str]":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{key}: expected a list of strings")
        if len(value) < field.get("min_items", 0):
            raise ConfigError(f"{key}: needs at least {field['min_items']} entry/entries")
        return value

    if ftype == "multiselect":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{key}: expected a list of strings")
        offered = set(field.get("options", []))
        extra = set(value) - offered
        if extra:
            raise ConfigError(f"{key}: {sorted(extra)} not in {sorted(offered)}")
        if len(value) < field.get("min_items", 0):
            raise ConfigError(f"{key}: needs at least {field['min_items']} selection(s)")
        return value

    raise ConfigError(f"{key}: unknown type {ftype!r}")


def validate(schema: dict, values: dict) -> dict:
    """Return cleaned values. Raises ConfigError naming the first bad field."""
    if not isinstance(values, dict):
        raise ConfigError("config must be a JSON object")
    by_key = {f["key"]: f for f in schema["fields"]}
    unknown = set(values) - set(by_key)
    if unknown:
        raise ConfigError(f"unknown key(s): {sorted(unknown)}")
    return {k: _check_field(by_key[k], v) for k, v in values.items()}


def defaults(job_id: str) -> dict:
    """Every field's declared default. Used by the panel to show placeholders."""
    return {f["key"]: f.get("default") for f in load_schema(job_id)["fields"]}


def load(job_id: str) -> dict:
    """Driver-facing. Returns validated overrides, or {} on any problem."""
    try:
        path = _job_dir(job_id) / "config.json"
    except ConfigError as e:
        _warn(str(e))
        return {}
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, OSError) as e:
        _warn(f"{path} unreadable ({e}); using built-in defaults")
        return {}
    try:
        return validate(load_schema(job_id), raw)
    except ConfigError as e:
        _warn(f"{path} rejected ({e}); using built-in defaults")
        return {}


def save(job_id: str, values: dict) -> Path:
    """Validate, back up the previous config, then write atomically."""
    cleaned = validate(load_schema(job_id), values)
    path = _job_dir(job_id) / "config.json"

    if path.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
        shutil.copy2(path, BACKUP_DIR / f"{job_id}.{stamp}.json")

    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    return path
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/jobcfg_test.py -v`
Expected: PASS, 22 tests.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/jobcfg.py tests-unit/scripts_test/jobcfg_test.py
git add scripts/jobcfg.py tests-unit/scripts_test/jobcfg_test.py
git commit -m "feat: per-job config layer with schema validation

Drivers read jobs/<id>/config.json through jobcfg.load, which never
raises: any problem falls back to the literal defaults in the driver.
The template field type checks str.format placeholders, catching the
lone-brace typo that would otherwise only surface on the next run."
```

---

### Task 2: Job registry and the three schemas

Declares what exists and what is editable. The drift test is the important part: it pins each schema default to the constant the driver ships today, so Task 3 cannot silently change behaviour.

**Files:**
- Create: `jobs/registry.json`
- Create: `jobs/ideogram/schema.json`, `jobs/demotivator/schema.json`, `jobs/background/schema.json`
- Create: `jobs/ideogram/config.json`, `jobs/demotivator/config.json`, `jobs/background/config.json` (each `{}`)
- Test: `tests-unit/scripts_test/job_registry_test.py`

**Interfaces:**
- Consumes: `jobcfg.load_schema`, `jobcfg.defaults` from Task 1.
- Produces: `jobs/registry.json`, read by the server in Task 7. Shape per entry:
  `{"id", "label", "title", "driver", "plist", "logs": [...], "output_dir", "editable": bool, "schedule_editable": bool}`.

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/job_registry_test.py`:

```python
"""Registry and schema tests for the job panel.

The drift tests are the point: every schema default must equal the constant the
driver ships today, so moving a knob into config cannot quietly change what the
job does.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/job_registry_test.py -v
"""
import json
from pathlib import Path

import pytest

import scripts.jobcfg as jc

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = json.loads((ROOT / "jobs" / "registry.json").read_text())
EDITABLE = [j["id"] for j in REGISTRY["jobs"] if j["editable"]]


def test_registry_lists_the_five_comfyui_jobs():
    assert {j["id"] for j in REGISTRY["jobs"]} == {
        "ideogram", "demotivator", "background", "gallery", "comfyui-server",
    }


def test_the_three_generators_are_editable():
    assert set(EDITABLE) == {"ideogram", "demotivator", "background"}


def test_comfyui_server_schedule_is_not_editable():
    server = next(j for j in REGISTRY["jobs"] if j["id"] == "comfyui-server")
    assert server["schedule_editable"] is False


@pytest.mark.parametrize("job", [j for j in REGISTRY["jobs"]], ids=lambda j: j["id"])
def test_registry_paths_exist(job):
    assert (ROOT / job["plist"]).is_file()
    if job["driver"]:
        assert (ROOT / job["driver"]).is_file()


@pytest.mark.parametrize("job_id", EDITABLE)
def test_every_editable_job_has_a_valid_schema(job_id):
    schema = jc.load_schema(job_id)
    assert schema["fields"]


@pytest.mark.parametrize("job_id", EDITABLE)
def test_shipped_config_is_empty_and_valid(job_id):
    assert jc.load(job_id) == {}


@pytest.mark.parametrize("job_id", EDITABLE)
def test_defaults_validate_against_their_own_schema(job_id):
    """Round-trip guard: a default that its own schema rejects is a broken schema."""
    jc.validate(jc.load_schema(job_id), jc.defaults(job_id))


# --- drift: schema defaults must match what the drivers ship today -----------

def test_ideogram_defaults_match_the_driver():
    import scripts.binary_veritas_generate as bv
    d = jc.defaults("ideogram")
    assert d["max_attempts"] == 4
    assert d["moods"] == bv.MOODS
    assert d["subject_pool"] == bv.SUBJECT_POOL
    assert d["scene_instruction"] == bv.SCENE_INSTRUCTION
    assert d["gemma"] == bv.GEMMA


def test_demotivator_defaults_match_the_driver():
    import scripts.demo_text as dt
    import scripts.demotivator_generate as dg
    d = jc.defaults("demotivator")
    assert d["max_attempts"] == 4
    assert d["moods"] == dt.MOODS
    assert d["scene_instruction"] == dg.SCENE_INSTRUCTION
    assert d["gemma"] == dg.GEMMA


def test_background_defaults_match_the_driver():
    import scripts.bg_generate as bg
    import scripts.bg_prompt as bp
    import scripts.bg_tiles as bt
    d = jc.defaults("background")
    assert d["instruction"] == bp.INSTRUCTION
    assert d["subject_pool"] == bp.SUBJECT_POOL
    assert d["tile_prompt"] == bg.TILE_PROMPT
    assert d["base_width"] == bg.BASE_W
    assert d["base_height"] == bg.BASE_H
    assert d["tile_poll_tries"] == bg.TILE_POLL_TRIES
    assert d["steps"] == 8
    assert d["denoise"] == bt.DENOISE_HI
    assert d["tile"] == bt.TILE
    assert d["overlap"] == bt.OVERLAP


def test_render_defaults_match_the_workflow_templates():
    """width/height/steps live in the template JSON, not the drivers."""
    for job_id, tmpl in (
        ("ideogram", "workflows/binary_veritas_api.json"),
        ("demotivator", "workflows/demotivator_api.json"),
    ):
        graph = json.loads((ROOT / tmpl).read_text())
        d = jc.defaults(job_id)
        assert d["width"] == graph["latent"]["inputs"]["width"]
        assert d["height"] == graph["latent"]["inputs"]["height"]
        assert d["steps"] == graph["scheduler"]["inputs"]["steps"]


def test_instruction_defaults_declare_the_placeholders_their_drivers_pass():
    """ideogram formats with quote/source/subject; the others with subject only."""
    def placeholders_of(job_id, key):
        field = next(f for f in jc.load_schema(job_id)["fields"] if f["key"] == key)
        return set(field["placeholders"])

    assert placeholders_of("ideogram", "scene_instruction") == {"quote", "source", "subject"}
    assert placeholders_of("demotivator", "scene_instruction") == {"subject"}
    assert placeholders_of("background", "instruction") == {"subject"}
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/job_registry_test.py -v`
Expected: collection error, `FileNotFoundError: .../jobs/registry.json`.

- [ ] **Step 3: Write the registry**

Create `jobs/registry.json`:

```json
{
  "jobs": [
    {
      "id": "ideogram",
      "label": "com.binaryveritas.ideogram",
      "title": "Binary Veritas",
      "driver": "scripts/binary_veritas_generate.py",
      "plist": "launchd/com.binaryveritas.ideogram.plist",
      "logs": ["logs/binary_veritas.log", "logs/launchd.out.log", "logs/launchd.err.log"],
      "output_dir": "output/BinaryVeritas",
      "editable": true,
      "schedule_editable": true
    },
    {
      "id": "demotivator",
      "label": "com.binaryveritas.demotivator",
      "title": "Demotivator",
      "driver": "scripts/demotivator_generate.py",
      "plist": "launchd/com.binaryveritas.demotivator.plist",
      "logs": ["logs/demotivator.log", "logs/demotivator.launchd.out.log", "logs/demotivator.launchd.err.log"],
      "output_dir": "output/Demotivator",
      "editable": true,
      "schedule_editable": true
    },
    {
      "id": "background",
      "label": "com.binaryveritas.background",
      "title": "Monitor Wall Background",
      "driver": "scripts/bg_generate.py",
      "plist": "launchd/com.binaryveritas.background.plist",
      "logs": ["logs/background.log", "logs/background.launchd.out.log", "logs/background.launchd.err.log"],
      "output_dir": "output/Backgrounds/nightly",
      "editable": true,
      "schedule_editable": true
    },
    {
      "id": "gallery",
      "label": "com.binaryveritas.gallery",
      "title": "Gallery Builder",
      "driver": "scripts/bv_build_gallery.py",
      "plist": "launchd/com.binaryveritas.gallery.plist",
      "logs": ["logs/gallery.out.log", "logs/gallery.err.log"],
      "output_dir": null,
      "editable": false,
      "schedule_editable": true
    },
    {
      "id": "comfyui-server",
      "label": "com.binaryveritas.comfyui-server",
      "title": "ComfyUI Server",
      "driver": null,
      "plist": "launchd/com.binaryveritas.comfyui-server.plist",
      "logs": ["logs/comfyui-server.err.log", "logs/comfyui-server.out.log"],
      "output_dir": null,
      "editable": false,
      "schedule_editable": false
    }
  ]
}
```

- [ ] **Step 4: Write the three schemas**

The instruction and subject-pool defaults are long. Do **not** retype them by hand — generate the schema files from the drivers themselves so the drift test passes by construction. Run this once from the ComfyUI root:

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python - <<'PY'
import json
from pathlib import Path

import scripts.bg_generate as bg
import scripts.bg_prompt as bp
import scripts.bg_tiles as bt
import scripts.binary_veritas_generate as bv
import scripts.demo_text as dt
import scripts.demotivator_generate as dg

ROOT = Path(".")
GEMMA_HELP = "CLIP/text model used to write the scene. Must exist in models/text_encoders."

schemas = {
    "ideogram": {"fields": [
        {"key": "scene_instruction", "type": "template", "rows": 22,
         "placeholders": ["quote", "source", "subject"],
         "label": "Scene instruction",
         "help": "Sent to gemma. Literal braces must be doubled: {{\"k\": \"v\"}}.",
         "default": bv.SCENE_INSTRUCTION},
        {"key": "subject_pool", "type": "list[str]", "min_items": 1,
         "label": "Subject pool",
         "help": "One is drawn per run. A pool stops gemma converging on one template.",
         "default": bv.SUBJECT_POOL},
        {"key": "moods", "type": "multiselect", "min_items": 1,
         "options": ["inspirational", "energetic", "calm", "retro"],
         "label": "Typography moods",
         "help": "PIL quote overlay style, chosen at random per successful render.",
         "default": bv.MOODS},
        {"key": "max_attempts", "type": "int", "min": 1, "max": 8,
         "label": "Max attempts",
         "help": "Re-rolls past Ideogram's false-positive safety blocks.",
         "default": bv.MAX_ATTEMPTS},
        {"key": "width", "type": "int", "min": 256, "max": 2048, "step": 16,
         "label": "Width", "default": 832},
        {"key": "height", "type": "int", "min": 256, "max": 2048, "step": 16,
         "label": "Height", "default": 1472},
        {"key": "steps", "type": "int", "min": 1, "max": 60,
         "label": "Sampler steps", "default": 28},
        {"key": "gemma", "type": "str", "label": "Scene model",
         "help": GEMMA_HELP, "default": bv.GEMMA},
    ]},
    "demotivator": {"fields": [
        {"key": "scene_instruction", "type": "template", "rows": 22,
         "placeholders": ["subject"],
         "label": "Scene instruction",
         "help": "Sent to gemma. Literal braces must be doubled: {{\"k\": \"v\"}}.",
         "default": dg.SCENE_INSTRUCTION},
        {"key": "moods", "type": "multiselect", "min_items": 1,
         "options": ["classic", "cinematic", "vintage", "stark"],
         "label": "Typography moods", "default": dt.MOODS},
        {"key": "max_attempts", "type": "int", "min": 1, "max": 8,
         "label": "Max attempts",
         "help": "Re-rolls past Ideogram's false-positive safety blocks.",
         "default": dg.MAX_ATTEMPTS},
        {"key": "width", "type": "int", "min": 256, "max": 2048, "step": 16,
         "label": "Width", "default": 832},
        {"key": "height", "type": "int", "min": 256, "max": 2048, "step": 16,
         "label": "Height", "default": 1472},
        {"key": "steps", "type": "int", "min": 1, "max": 60,
         "label": "Sampler steps", "default": 28},
        {"key": "gemma", "type": "str", "label": "Scene model",
         "help": GEMMA_HELP, "default": dg.GEMMA},
    ]},
    "background": {"fields": [
        {"key": "instruction", "type": "template", "rows": 18,
         "placeholders": ["subject"],
         "label": "Prompt instruction",
         "help": "Sent to gemma; it returns a 30-60 word wallpaper prompt.",
         "default": bp.INSTRUCTION},
        {"key": "subject_pool", "type": "list[str]", "min_items": 1,
         "label": "Subject pool", "default": bp.SUBJECT_POOL},
        {"key": "tile_prompt", "type": "text", "rows": 2,
         "label": "Tile refine prompt",
         "help": "Deliberately carries no compositional content. Giving a tile the "
                 "full scene prompt makes an empty-sky tile hallucinate the subject.",
         "default": bg.TILE_PROMPT},
        {"key": "base_width", "type": "int", "min": 512, "max": 4096, "step": 16,
         "label": "Base width",
         "help": "Base render, upscaled 4x to the 7680x2880 wall.",
         "default": bg.BASE_W},
        {"key": "base_height", "type": "int", "min": 256, "max": 2048, "step": 16,
         "label": "Base height", "default": bg.BASE_H},
        {"key": "steps", "type": "int", "min": 1, "max": 40,
         "label": "Sampler steps", "default": 8},
        {"key": "denoise", "type": "float", "min": 0.0, "max": 1.0,
         "label": "Tile denoise", "default": bt.DENOISE_HI},
        {"key": "tile", "type": "int", "min": 256, "max": 2048, "step": 64,
         "label": "Tile size", "default": bt.TILE},
        {"key": "overlap", "type": "int", "min": 0, "max": 512, "step": 16,
         "label": "Tile overlap", "default": bt.OVERLAP},
        {"key": "prune", "type": "int", "min": 0, "max": 365,
         "label": "Keep N outputs",
         "help": "0 keeps everything. The launchd agent passes 30.",
         "default": 30},
        {"key": "tile_poll_tries", "type": "int", "min": 60, "max": 1200,
         "label": "Tile poll ceiling",
         "help": "5s intervals. 480 = 40 min. High on purpose: a tile can sit "
                 "behind another job's render.",
         "default": bg.TILE_POLL_TRIES},
        {"key": "gemma", "type": "str", "label": "Prompt model",
         "help": GEMMA_HELP, "default": bp.GEMMA},
    ]},
}

for job_id, schema in schemas.items():
    d = ROOT / "jobs" / job_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "schema.json").write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n")
    (d / "config.json").write_text("{}\n")
    print("wrote", d)
PY
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/job_registry_test.py -v`
Expected: PASS.

If `test_background_defaults_match_the_driver` fails on `denoise`, `tile`, or `overlap`, read the real constants out of `scripts/bg_tiles.py` and fix the generator script above — the driver is the source of truth, not this plan.

- [ ] **Step 6: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check tests-unit/scripts_test/job_registry_test.py
git add jobs/ tests-unit/scripts_test/job_registry_test.py
git commit -m "feat: job registry and schemas for the three generators

Schema defaults are generated from the drivers, and a drift test pins
them there, so moving a knob into config cannot change what a job does."
```

---

### Task 3: Wire the three drivers to `jobcfg`

Behaviour-preserving by construction: every lookup keeps the current literal as its fallback.

**Files:**
- Modify: `scripts/binary_veritas_generate.py` (constants block ~30-44, `gen_scene` ~157, `render_once` ~204-205)
- Modify: `scripts/demotivator_generate.py` (constants block ~32-37, `gen_scene` ~126, its render function)
- Modify: `scripts/bg_prompt.py` (constants ~18-57, `scene_prompt` ~78)
- Modify: `scripts/bg_generate.py` (constants ~34-49, `argparse` block ~275-295)
- Test: `tests-unit/scripts_test/driver_config_test.py`

**Interfaces:**
- Consumes: `jobcfg.load(job_id) -> dict` from Task 1; schemas from Task 2.
- Produces: module-level `CFG` in each driver, and `apply_render_config(graph, cfg)` in the two poster drivers with signature `(dict, dict) -> dict` (mutates and returns `graph`).

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/driver_config_test.py`:

```python
"""The drivers must behave identically with no config file, and honour one when
present.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/driver_config_test.py -v
"""
import json
from pathlib import Path

import scripts.binary_veritas_generate as bv
import scripts.demotivator_generate as dg

ROOT = Path(__file__).resolve().parents[2]


def test_shipped_configs_are_empty_so_constants_are_unchanged():
    """Guards the migration itself: with {} on disk, nothing may have moved."""
    assert json.loads((ROOT / "jobs" / "ideogram" / "config.json").read_text()) == {}
    assert bv.MAX_ATTEMPTS == 4
    assert bv.MOODS == ["inspirational", "energetic", "calm", "retro"]
    assert len(bv.SUBJECT_POOL) == 20
    assert bv.GEMMA == "gemma4_e4b_it_fp8_scaled.safetensors"


def test_apply_render_config_is_a_noop_when_config_is_empty():
    graph = json.loads((ROOT / "workflows" / "binary_veritas_api.json").read_text())
    before = json.dumps(graph, sort_keys=True)
    bv.apply_render_config(graph, {})
    assert json.dumps(graph, sort_keys=True) == before


def test_apply_render_config_patches_the_named_nodes():
    graph = json.loads((ROOT / "workflows" / "binary_veritas_api.json").read_text())
    bv.apply_render_config(graph, {"width": 1024, "height": 1024, "steps": 12})
    assert graph["latent"]["inputs"]["width"] == 1024
    assert graph["latent"]["inputs"]["height"] == 1024
    assert graph["scheduler"]["inputs"]["steps"] == 12


def test_apply_render_config_ignores_a_node_the_template_lacks():
    """A trimmed template must not crash a run."""
    bv.apply_render_config({"latent": {"inputs": {}}}, {"steps": 12})


def test_demotivator_has_the_same_render_hook():
    graph = json.loads((ROOT / "workflows" / "demotivator_api.json").read_text())
    dg.apply_render_config(graph, {"steps": 9})
    assert graph["scheduler"]["inputs"]["steps"] == 9


def test_instruction_defaults_still_format():
    """The exact call each driver makes at runtime."""
    bv.SCENE_INSTRUCTION.format(quote="q", source="s", subject="a lake")
    dg.SCENE_INSTRUCTION.format(subject="a lake")

    import scripts.bg_prompt as bp
    bp.INSTRUCTION.format(subject="a lake")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/driver_config_test.py -v`
Expected: FAIL, `AttributeError: module 'scripts.binary_veritas_generate' has no attribute 'apply_render_config'`.

- [ ] **Step 3: Wire `binary_veritas_generate.py`**

Add the import next to the existing `scripts.*` imports:

```python
from scripts import jobcfg  # noqa: E402
```

Replace the constants block so each value reads config with its current literal as fallback. `SCENE_INSTRUCTION` and `SUBJECT_POOL` keep their long literals — only the assignment changes:

```python
CFG = jobcfg.load("ideogram")

SERVER = "http://127.0.0.1:8188"
TEMPLATE = ROOT / "workflows" / "binary_veritas_api.json"
IMG_DIR = ROOT / "output" / "BinaryVeritas"
LOGFILE = ROOT / "logs" / "binary_veritas.log"
GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")
MAX_ATTEMPTS = CFG.get("max_attempts", 4)

MOODS = CFG.get("moods", ["inspirational", "energetic", "calm", "retro"])

SUBJECT_POOL = CFG.get("subject_pool", [
    "a calm ocean or coastline under shifting light",
    # ... the existing 20 entries, unchanged ...
])

SCENE_INSTRUCTION = CFG.get("scene_instruction", (
    "You design image scenes for inspirational posters. ..."
    # ... the existing literal, unchanged ...
))
```

Add the render hook just above `render_once`:

```python
# width/height/steps live in the workflow template, not here, so a config
# override patches the graph the same way the caption and seed already do.
RENDER_NODES = {
    "width": ("latent", "width"),
    "height": ("latent", "height"),
    "steps": ("scheduler", "steps"),
}


def apply_render_config(graph: dict, cfg: dict) -> dict:
    """Patch template render settings from config. Missing nodes are skipped."""
    for key, (node, field) in RENDER_NODES.items():
        if key in cfg and node in graph:
            graph[node].setdefault("inputs", {})[field] = cfg[key]
    return graph
```

Call it in `render_once`, immediately after the graph is loaded:

```python
    graph = copy.deepcopy(json.load(open(TEMPLATE)))
    apply_render_config(graph, CFG)
    graph["clip_encode"]["inputs"]["text"] = json.dumps(caption, ensure_ascii=False)
    graph["noise"]["inputs"]["noise_seed"] = random.randint(0, 2**63 - 1)
```

- [ ] **Step 4: Wire `demotivator_generate.py` the same way**

Same import, `CFG = jobcfg.load("demotivator")`, same `RENDER_NODES` and `apply_render_config` (its template uses the same node ids), and:

```python
GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")
MAX_ATTEMPTS = CFG.get("max_attempts", 4)
SCENE_INSTRUCTION = CFG.get("scene_instruction", (
    # ... existing literal ...
))
```

Its moods come from `scripts.demo_text`. Override at the point of use rather than reaching into that module — find the `random.choice(MOODS)` call in its main loop and leave it, but change the import-time binding:

```python
from scripts.demo_text import MOODS as _DEFAULT_MOODS, render_demotivator  # noqa: E402
MOODS = CFG.get("moods", _DEFAULT_MOODS)
```

- [ ] **Step 5: Wire `bg_prompt.py`**

```python
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("background")

GEMMA = CFG.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors")
SUBJECT_POOL = CFG.get("subject_pool", [ ... existing 16 entries ... ])
INSTRUCTION = CFG.get("instruction", ( ... existing literal ... ))
```

- [ ] **Step 6: Wire `bg_generate.py` argparse defaults**

Its settings are argparse defaults, and its plist passes `--out` and `--prune 30`. Config supplies the *default*, so an explicit flag still wins and manual runs are unaffected:

```python
from scripts import jobcfg  # noqa: E402

CFG = jobcfg.load("background")

BASE_W = CFG.get("base_width", 1920)
BASE_H = CFG.get("base_height", 720)
TILE_PROMPT = CFG.get("tile_prompt", "sharp focus, fine natural texture, crisp detail, high quality")
TILE_POLL_TRIES = CFG.get("tile_poll_tries", 480)
```

and in the parser:

```python
    p.add_argument("--steps", type=int, default=CFG.get("steps", 8))
    p.add_argument("--denoise", type=float, default=CFG.get("denoise", bt.DENOISE_HI))
    p.add_argument("--tile", type=int, default=CFG.get("tile", bt.TILE))
    p.add_argument("--overlap", type=int, default=CFG.get("overlap", bt.OVERLAP))
    p.add_argument("--prune", type=int, default=CFG.get("prune", 0),
                   help=...)  # keep the existing help text
```

Leave `TARGET_W`/`TARGET_H` alone — they describe the physical monitor wall.

- [ ] **Step 7: Run the full scripts test suite**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/ -v`
Expected: PASS, including the Task 2 drift tests and the pre-existing `bg_prompt_test.py`.

- [ ] **Step 8: Verify each driver still imports and reports unchanged constants**

Run:

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python -c "
import scripts.binary_veritas_generate as bv, scripts.demotivator_generate as dg, scripts.bg_generate as bg
print(bv.MAX_ATTEMPTS, len(bv.SUBJECT_POOL), bv.MOODS)
print(dg.MAX_ATTEMPTS, dg.MOODS)
print(bg.BASE_W, bg.BASE_H, bg.TILE_POLL_TRIES)
"
```

Expected exactly:
```
4 20 ['inspirational', 'energetic', 'calm', 'retro']
4 ['classic', 'cinematic', 'vintage', 'stark']
1920 720 480
```

- [ ] **Step 9: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/ tests-unit/scripts_test/
git add scripts/ tests-unit/scripts_test/driver_config_test.py
git commit -m "feat: read job settings from config, keeping literals as fallbacks

Every lookup is CFG.get(key, <the existing literal>), so an absent or
rejected config leaves each job running exactly as before. Template
render settings patch the graph the way caption and seed already do."
```

---

### Task 4: `panel_sched` — parse a plist into the schedule model

Read-only half. Uses `plistlib`, which is safe here because nothing is written back.

**Files:**
- Create: `scripts/panel_sched.py`
- Test: `tests-unit/scripts_test/panel_sched_test.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `panel_sched.parse(path: Path) -> dict` — a model, or `{"mode": "unknown", "raw": <str>}`
  - `panel_sched.ScheduleError(ValueError)`
  - Model shapes: `{"mode":"interval","seconds":int}`, `{"mode":"daily_at","time":"HH:MM"}`, `{"mode":"times","times":["HH:MM",...]}`, `{"mode":"hourly_at","minute":int,"pause":{"from":"HH:MM","to":"HH:MM"}|None}`, `{"mode":"watch","paths":[str]}`, `{"mode":"keepalive","throttle":int|None}`

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/panel_sched_test.py`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_sched_test.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'scripts.panel_sched'`.

- [ ] **Step 3: Write the parser**

Create `scripts/panel_sched.py`:

```python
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
    except ScheduleError as e:
        return {"mode": "unknown", "raw": str(e)}

    return {"mode": "unknown", "raw": "no recognised trigger key"}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_sched_test.py -v`
Expected: PASS, 11 tests.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_sched.py tests-unit/scripts_test/panel_sched_test.py
git add scripts/panel_sched.py tests-unit/scripts_test/panel_sched_test.py
git commit -m "feat: parse launchd plists into an editable schedule model

The demotivator's 19-entry array reads back as an hourly schedule with a
20:00-01:30 pause, so the RAM-collision window is two fields rather than
hand-maintained XML. Anything unmappable reports as unknown so the panel
refuses to guess."
```

---

### Task 5: `panel_sched` — render a model back to a plist

The byte-identical round-trip is the load-bearing test in this whole plan. It proves the writer preserves both the comments and the existing formatting.

**Files:**
- Modify: `scripts/panel_sched.py`
- Modify: `tests-unit/scripts_test/panel_sched_test.py`

**Interfaces:**
- Consumes: `parse`, `ScheduleError`, `_minutes`, `_in_pause` from Task 4.
- Produces:
  - `panel_sched.validate_model(model: dict) -> dict` — raises `ScheduleError`
  - `panel_sched.render_trigger(model: dict, indent: str = "    ") -> str` — the `<key>…</key>` line plus its value element, no trailing newline
  - `panel_sched.splice(text: str, model: dict) -> str` — plist text with its trigger block replaced

- [ ] **Step 1: Write the failing tests**

Append to `tests-unit/scripts_test/panel_sched_test.py`:

```python
# --- rendering and splicing --------------------------------------------------

ROUND_TRIP = ["ideogram", "demotivator", "background", "gallery"]


@pytest.mark.parametrize("name", ROUND_TRIP)
def test_round_trip_is_byte_identical(name):
    """Parse -> model -> render -> splice must reproduce the file exactly.

    This is what protects the comments explaining the pause window, and it means
    saving an unedited schedule churns nothing.
    """
    original = plist(name).read_text()
    assert ps.splice(original, ps.parse(plist(name))) == original


@pytest.mark.parametrize("name", ROUND_TRIP)
def test_splice_changes_nothing_outside_the_trigger_block(name):
    original = plist(name).read_text()
    out = ps.splice(original, {"mode": "daily_at", "time": "05:07"})
    for marker in ("<key>Label</key>", "<key>ProgramArguments</key>",
                   "<key>StandardOutPath</key>"):
        assert marker in out
    assert out.count("<!--") == original.count("<!--")
    assert out.endswith("</plist>\n")


def test_splice_preserves_the_demotivator_comment_verbatim():
    original = plist("demotivator").read_text()
    comment = original[original.index("<!--"):original.index("-->") + 3]
    out = ps.splice(original, {"mode": "hourly_at", "minute": 45, "pause": None})
    assert comment in out


def test_edited_schedule_reparses_to_what_was_asked_for():
    original = plist("demotivator").read_text()
    model = {"mode": "hourly_at", "minute": 45,
             "pause": {"from": "22:00", "to": "06:45"}}
    out = ps.splice(original, model)
    import plistlib
    entries = plistlib.loads(out.encode())["StartCalendarInterval"]
    assert {e["Minute"] for e in entries} == {45}
    assert sorted(e["Hour"] for e in entries) == [6, 7, 8, 9, 10, 11, 12, 13, 14,
                                                  15, 16, 17, 18, 19, 20, 21]


def test_hourly_with_pause_reproduces_the_current_19_entries():
    model = {"mode": "hourly_at", "minute": 30,
             "pause": {"from": "20:00", "to": "01:30"}}
    block = ps.render_trigger(model)
    assert block.count("<dict>") == 19
    assert "<integer>1</integer><key>Minute</key><integer>30</integer>" in block
    assert "<integer>20</integer>" not in block


def test_render_uses_multiline_form_for_a_single_time():
    block = ps.render_trigger({"mode": "daily_at", "time": "02:00"})
    assert block == (
        "    <key>StartCalendarInterval</key>\n"
        "    <dict>\n"
        "        <key>Hour</key>\n"
        "        <integer>2</integer>\n"
        "        <key>Minute</key>\n"
        "        <integer>0</integer>\n"
        "    </dict>"
    )


def test_render_interval():
    assert ps.render_trigger({"mode": "interval", "seconds": 3600}) == (
        "    <key>StartInterval</key>\n    <integer>3600</integer>"
    )


def test_render_escapes_xml_in_watch_paths():
    block = ps.render_trigger({"mode": "watch", "paths": ["/tmp/a&b"]})
    assert "&amp;" in block and "a&b" not in block


# --- validation --------------------------------------------------------------

@pytest.mark.parametrize("model", [
    {"mode": "daily_at", "time": "25:00"},
    {"mode": "daily_at", "time": "9am"},
    {"mode": "hourly_at", "minute": 60},
    {"mode": "hourly_at", "minute": -1},
    {"mode": "interval", "seconds": 0},
    {"mode": "times", "times": []},
    {"mode": "watch", "paths": []},
    {"mode": "nonsense"},
])
def test_validate_rejects_bad_models(model):
    with pytest.raises(ps.ScheduleError):
        ps.validate_model(model)


def test_validate_rejects_a_pause_that_swallows_every_hour():
    with pytest.raises(ps.ScheduleError, match="never run"):
        ps.validate_model({"mode": "hourly_at", "minute": 0,
                           "pause": {"from": "00:00", "to": "00:00"}})


def test_splice_refuses_a_keepalive_plist():
    """The ComfyUI server job is not schedulable from the panel."""
    with pytest.raises(ps.ScheduleError):
        ps.splice(plist("comfyui-server").read_text(),
                  {"mode": "daily_at", "time": "03:00"})
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_sched_test.py -v`
Expected: FAIL, `AttributeError: module 'scripts.panel_sched' has no attribute 'render_trigger'`.

- [ ] **Step 3: Add validation, rendering, and splicing**

Append to `scripts/panel_sched.py`:

```python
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
    """Hours an hourly_at model actually fires on, after its pause window."""
    minute, pause = model["minute"], model.get("pause")
    if not pause:
        return list(range(24))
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
        nxt_open = text.find(open_tag, cursor)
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
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_sched_test.py -v`
Expected: PASS.

If `test_round_trip_is_byte_identical` fails, diff the rendered block against the original rather than loosening the test — it is the guarantee that saving an unedited schedule changes nothing:

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python -c "
import difflib, scripts.panel_sched as ps
from pathlib import Path
p = Path('launchd/com.binaryveritas.demotivator.plist')
o = p.read_text()
print('\n'.join(difflib.unified_diff(o.splitlines(), ps.splice(o, ps.parse(p)).splitlines(), lineterm='')))
"
```

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_sched.py tests-unit/scripts_test/panel_sched_test.py
git add scripts/panel_sched.py tests-unit/scripts_test/panel_sched_test.py
git commit -m "feat: render a schedule model back into a plist by text splice

Round-trips all four schedulable plists byte-identically, so comments
survive and an unedited save churns nothing. plistlib is read-only here
because it would drop those comments."
```

---

### Task 6: `panel_sched` — install a schedule with backup and rollback

The only code in the system that can take a job down. Rollback is the reason it is its own task.

**Files:**
- Modify: `scripts/panel_sched.py`
- Test: `tests-unit/scripts_test/panel_install_test.py`

**Interfaces:**
- Consumes: `splice`, `validate_model`, `ScheduleError` from Task 5.
- Produces:
  - `panel_sched.install(repo_plist: Path, model: dict, *, runner=subprocess.run) -> dict` — returns `{"ok": True, "backup": str}` or raises `ScheduleError`
  - `panel_sched.LAUNCH_AGENTS: Path` — `~/Library/LaunchAgents`, monkeypatchable
  - `panel_sched.PLIST_BACKUP_DIR: Path`

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/panel_install_test.py`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_install_test.py -v`
Expected: FAIL, `AttributeError: module 'scripts.panel_sched' has no attribute 'install'`.

- [ ] **Step 3: Write the installer**

Add to the imports at the top of `scripts/panel_sched.py`:

```python
import os
import shutil
import subprocess
from datetime import datetime
```

and append:

```python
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
        _write_both(repo_plist, original)
        runner(["/bin/launchctl", "bootstrap", _domain(), str(installed)],
               capture_output=True, text=True)
        raise ScheduleError(
            f"launchctl rejected the new schedule ({boot.stderr.strip() or boot.returncode}); "
            f"the previous plist has been restored and reloaded"
        )

    return {"ok": True, "backup": str(backup)}
```

Also add near the top, beside `TRIGGER_KEYS`:

```python
ROOT_DIR = Path(__file__).resolve().parent.parent
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_install_test.py -v`
Expected: PASS, 8 tests.

- [ ] **Step 5: Run the whole scripts suite**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/ -v`
Expected: PASS.

- [ ] **Step 6: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_sched.py tests-unit/scripts_test/panel_install_test.py
git add scripts/panel_sched.py tests-unit/scripts_test/panel_install_test.py
git commit -m "feat: install a schedule with plutil lint, dual write, and rollback

Writes the repo copy and the ~/Library/LaunchAgents copy so jobctl keeps
working, and restores plus re-bootstraps the previous plist if launchctl
rejects the new one. Every subprocess call is a fixed argv list."
```

---

### Task 7: Panel server — app, job list, status, config endpoints

**Files:**
- Create: `scripts/panel_server.py`
- Test: `tests-unit/scripts_test/panel_server_test.py`

**Interfaces:**
- Consumes: `jobcfg.load/load_schema/validate/save/defaults/ConfigError`, `panel_sched.parse`.
- Produces:
  - `panel_server.make_app(*, runner=...) -> aiohttp.web.Application`
  - `panel_server.load_registry() -> dict[str, dict]` keyed by job id, paths resolved absolute
  - `panel_server.job_or_404(request) -> dict`
  - `panel_server.HOST = "127.0.0.1"`, `panel_server.PORT = 8199`

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/panel_server_test.py`:

```python
"""Panel HTTP API tests via the aiohttp test client.

launchctl is faked, so nothing here touches the real launchd domain.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v
"""
import subprocess

import pytest

import scripts.panel_server as psrv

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


@pytest.fixture
def client(aiohttp_client, loop):
    return loop.run_until_complete(aiohttp_client(psrv.make_app(runner=FakeRunner())))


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


async def test_put_config_saves_and_reads_back(client, monkeypatch, tmp_path):
    import scripts.jobcfg as jc
    monkeypatch.setattr(jc, "BACKUP_DIR", tmp_path / "backups")
    try:
        resp = await client.put("/api/jobs/ideogram/config", json={"max_attempts": 6})
        assert resp.status == 200
        body = await (await client.get("/api/jobs/ideogram/config")).json()
        assert body["values"] == {"max_attempts": 6}
    finally:
        jc.save("ideogram", {})


async def test_unknown_job_id_is_404(client):
    assert (await client.get("/api/jobs/nope/config")).status == 404


async def test_path_traversal_in_job_id_is_404(client):
    assert (await client.get("/api/jobs/..%2F..%2Fetc/config")).status == 404


async def test_index_is_served(client):
    resp = await client.get("/")
    assert resp.status == 200
    assert "text/html" in resp.headers["Content-Type"]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'scripts.panel_server'`.

- [ ] **Step 3: Write the server**

Create `scripts/panel_server.py`:

```python
#!/usr/bin/env python3
"""Control panel for the scheduled ComfyUI jobs.

Serves panel/ plus a JSON API on 127.0.0.1:8199. It writes plists and runs
launchctl, so it is unauthenticated ONLY because it is unreachable off-host.
Never bind 0.0.0.0.

aiohttp is used because ComfyUI already depends on it; nothing new is installed.
"""
import json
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
    domain = f"gui/{__import__('os').getuid()}"
    proc = runner(["/bin/launchctl", "print", f"{domain}/{label}"],
                  capture_output=True, text=True)
    if proc.returncode != 0:
        return {"loaded": False, "pid": None, "last_exit": None, "state": None}

    def field(pattern, cast=str):
        m = re.search(pattern, proc.stdout)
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
```

- [ ] **Step 4: Create a placeholder `panel/index.html` so the static routes resolve**

```bash
cd /Users/nterlace/Apps/ComfyUI && mkdir -p panel && cat > panel/index.html <<'HTML'
<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><title>ComfyUI Job Panel</title></head>
<body><p>Panel front end lands in Task 11.</p></body></html>
HTML
```

- [ ] **Step 5: Install the test dependency if absent, then run the tests**

`pytest-aiohttp` is already in `tests-unit/requirements.txt`. Confirm and run:

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "import pytest_aiohttp" || venv/bin/pip install -r tests-unit/requirements.txt
venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v
```

Expected: PASS, 11 tests.

- [ ] **Step 6: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_server.py tests-unit/scripts_test/panel_server_test.py
git add scripts/panel_server.py panel/index.html tests-unit/scripts_test/panel_server_test.py
git commit -m "feat: panel server with job list, status, and config endpoints

Binds 127.0.0.1 only. Job ids are matched against the registry before any
path is built, so a traversal attempt is a 404 rather than a file read."
```

---

### Task 8: Schedule and action endpoints

**Files:**
- Modify: `scripts/panel_server.py`
- Modify: `tests-unit/scripts_test/panel_server_test.py`

**Interfaces:**
- Consumes: `panel_sched.parse/validate_model/install/ScheduleError`, `job_or_404`, `_err` from Task 7.
- Produces: `GET|PUT /api/jobs/{job_id}/schedule`, `POST /api/jobs/{job_id}/action`, and `panel_server.ACTIONS = {"run", "start", "stop", "reload"}`.

- [ ] **Step 1: Write the failing tests**

Append to `tests-unit/scripts_test/panel_server_test.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v -k "schedule or action"`
Expected: FAIL with 404s — the routes do not exist.

- [ ] **Step 3: Add the endpoints**

Add to `scripts/panel_server.py`:

```python
import os

ACTIONS = {"run", "start", "stop", "reload"}


def _domain() -> str:
    return f"gui/{os.getuid()}"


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
        result = panel_sched.install(job["plist_path"], model,
                                     runner=request.app["runner"])
    except panel_sched.ScheduleError as e:
        return _err(str(e))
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

    if action == "run":
        cmds = [["/bin/launchctl", "kickstart", "-k", target]]
    elif action == "stop":
        cmds = [["/bin/launchctl", "bootout", target]]
    elif action == "start":
        cmds = [["/bin/launchctl", "bootstrap", _domain(), installed]]
    else:  # reload
        cmds = [["/bin/launchctl", "bootout", target],
                ["/bin/launchctl", "bootstrap", _domain(), installed]]

    results = [runner(c, capture_output=True, text=True) for c in cmds]
    failed = [r for r in results if r.returncode != 0]
    # `bootout` on an already-stopped job is a normal outcome, not an error.
    if failed and action != "stop":
        last = failed[-1]
        return _err(f"launchctl {action} failed: {(last.stderr or '').strip() or last.returncode}")
    return web.json_response({"ok": True, "status": _status(runner, label)})
```

and register them in `make_app`:

```python
        web.get("/api/jobs/{job_id}/schedule", get_schedule),
        web.put("/api/jobs/{job_id}/schedule", put_schedule),
        web.post("/api/jobs/{job_id}/schedule/preview", preview_schedule),
        web.post("/api/jobs/{job_id}/action", post_action),
```

Replace the inline `__import__('os').getuid()` in `_status` with `os.getuid()` now that `os` is imported at module level.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v`
Expected: PASS.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_server.py tests-unit/scripts_test/panel_server_test.py
git add scripts/panel_server.py tests-unit/scripts_test/panel_server_test.py
git commit -m "feat: schedule and launchctl action endpoints

Actions are an allowlisted set mapped to fixed argv lists. Schedule edits
go through panel_sched.install, so a rejected plist rolls back."
```

---

### Task 9: Log tail, output listing, and thumbnails

**Files:**
- Modify: `scripts/panel_server.py`
- Modify: `tests-unit/scripts_test/panel_server_test.py`

**Interfaces:**
- Consumes: `job_or_404`, `_err`.
- Produces: `GET /api/jobs/{job_id}/log`, `GET /api/jobs/{job_id}/outputs`, `GET /api/jobs/{job_id}/outputs/{name}`, and `panel_server.tail(path: Path, lines: int) -> str`.

- [ ] **Step 1: Write the failing tests**

Append to `tests-unit/scripts_test/panel_server_test.py`:

```python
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


async def test_log_endpoint_returns_named_files(client):
    body = await (await client.get("/api/jobs/ideogram/log?lines=5")).json()
    assert [f["name"] for f in body["files"]] == [
        "binary_veritas.log", "launchd.out.log", "launchd.err.log",
    ]


async def test_outputs_lists_newest_first(client):
    body = await (await client.get("/api/jobs/ideogram/outputs?n=3")).json()
    names = [o["name"] for o in body["outputs"]]
    assert len(names) <= 3
    mtimes = [o["mtime"] for o in body["outputs"]]
    assert mtimes == sorted(mtimes, reverse=True)


async def test_outputs_is_empty_for_a_job_without_an_output_dir(client):
    body = await (await client.get("/api/jobs/gallery/outputs")).json()
    assert body["outputs"] == []


async def test_output_file_rejects_a_traversal_attempt(client):
    resp = await client.get("/api/jobs/ideogram/outputs/..%2F..%2F..%2Fetc%2Fpasswd")
    assert resp.status in (400, 404)


async def test_output_file_rejects_a_name_with_a_slash(client):
    assert (await client.get("/api/jobs/ideogram/outputs/sub%2Ffile.png")).status in (400, 404)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v -k "tail or log or output"`
Expected: FAIL, `AttributeError: module 'scripts.panel_server' has no attribute 'tail'`.

- [ ] **Step 3: Add the endpoints**

Add to `scripts/panel_server.py`:

```python
import asyncio

MAX_LOG_LINES = 2000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def tail(path: Path, lines: int) -> str:
    """Last `lines` lines, read from the end.

    The launchd .out.log files grow without bound, so this seeks rather than
    reading the file into memory.
    """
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
        lines = min(int(request.query.get("lines", 200)), MAX_LOG_LINES)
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
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    return resp


async def get_outputs(request: web.Request) -> web.Response:
    job = job_or_404(request)
    directory = job["output_path"]
    if directory is None or not directory.is_dir():
        return web.json_response({"outputs": []})
    try:
        count = min(int(request.query.get("n", 6)), 50)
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
```

Register in `make_app`:

```python
        web.get("/api/jobs/{job_id}/log", get_log),
        web.get("/api/jobs/{job_id}/log/stream", stream_log),
        web.get("/api/jobs/{job_id}/outputs", get_outputs),
        web.get("/api/jobs/{job_id}/outputs/{name}", get_output_file),
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_server_test.py -v`
Expected: PASS.

- [ ] **Step 5: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_server.py tests-unit/scripts_test/panel_server_test.py
git add scripts/panel_server.py tests-unit/scripts_test/panel_server_test.py
git commit -m "feat: log tail, SSE follow, and recent output thumbnails

tail() seeks from the end because the launchd .out.log files grow without
bound. Output names are validated as names and the resolved path is
confirmed to sit inside the job's own output directory."
```

---

### Task 10: Prompt dry-run endpoint

The fast feedback loop: seconds instead of the 20–80 minutes a full Binary Veritas run can take.

**Files:**
- Create: `scripts/panel_preview.py`
- Modify: `scripts/panel_server.py`
- Test: `tests-unit/scripts_test/panel_preview_test.py`

**Interfaces:**
- Consumes: `jobcfg.load_schema/defaults`.
- Produces:
  - `panel_preview.build_graph(job_id: str, values: dict, seed: int) -> dict` — the gemma-only ComfyUI graph
  - `panel_preview.sample_context(job_id: str) -> dict` — placeholder values to format the instruction with
  - `POST /api/jobs/{job_id}/preview`

- [ ] **Step 1: Write the failing test**

Create `tests-unit/scripts_test/panel_preview_test.py`:

```python
"""Dry-run prompt preview: build the gemma-only graph, never a render.

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/panel_preview_test.py -v
"""
import pytest

import scripts.jobcfg as jc
import scripts.panel_preview as pp


def test_sample_context_covers_every_declared_placeholder():
    for job_id in ("ideogram", "demotivator", "background"):
        key = "instruction" if job_id == "background" else "scene_instruction"
        field = next(f for f in jc.load_schema(job_id)["fields"] if f["key"] == key)
        assert set(field["placeholders"]) <= set(pp.sample_context(job_id))


def test_build_graph_uses_only_text_nodes():
    """A preview must never queue an image render."""
    graph = pp.build_graph("ideogram", jc.defaults("ideogram"), seed=1)
    kinds = {n["class_type"] for n in graph.values()}
    assert kinds == {"CLIPLoader", "TextGenerate", "PreviewAny"}
    assert not any(k in kinds for k in ("KSampler", "SaveImage", "VAEDecode"))


def test_build_graph_formats_the_instruction():
    graph = pp.build_graph("demotivator", jc.defaults("demotivator"), seed=7)
    prompt = graph["gen"]["inputs"]["prompt"]
    assert "{subject}" not in prompt
    assert "{{" not in prompt


def test_build_graph_uses_the_configured_model():
    graph = pp.build_graph("ideogram", {**jc.defaults("ideogram"), "gemma": "other.safetensors"},
                           seed=1)
    assert graph["clip"]["inputs"]["clip_name"] == "other.safetensors"


def test_build_graph_is_seed_stable():
    a = pp.build_graph("ideogram", jc.defaults("ideogram"), seed=5)
    b = pp.build_graph("ideogram", jc.defaults("ideogram"), seed=5)
    assert a == b


def test_build_graph_rejects_a_template_that_does_not_format():
    values = {**jc.defaults("ideogram"), "scene_instruction": "Draw {nonesuch}."}
    with pytest.raises(jc.ConfigError):
        pp.build_graph("ideogram", values, seed=1)


def test_build_graph_refuses_a_job_with_no_instruction():
    with pytest.raises(jc.ConfigError):
        pp.build_graph("gallery", {}, seed=1)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/panel_preview_test.py -v`
Expected: collection error, `ModuleNotFoundError: No module named 'scripts.panel_preview'`.

- [ ] **Step 3: Write the preview builder**

Create `scripts/panel_preview.py`:

```python
#!/usr/bin/env python3
"""Dry-run a job's prompt: ask gemma for a scene, queue no image.

The drivers spend 20-80 minutes on a full run, most of it in the image model.
Editing an instruction needs faster feedback than that, so this submits only the
CLIPLoader -> TextGenerate -> PreviewAny sub-graph the drivers already use for
scene generation.
"""
import json
import urllib.request
from pathlib import Path

from scripts import jobcfg

ROOT = Path(__file__).resolve().parent.parent
SERVER = "http://127.0.0.1:8188"

# Which config key holds the instruction, and what the driver formats it with.
INSTRUCTION_KEY = {
    "ideogram": "scene_instruction",
    "demotivator": "scene_instruction",
    "background": "instruction",
}

MAX_LENGTH = {"ideogram": 512, "demotivator": 512, "background": 256}


def sample_context(job_id: str) -> dict:
    """Stand-in values for the placeholders the driver supplies at runtime."""
    contexts = {
        "ideogram": {
            "quote": "The light shines in the darkness",
            "source": "John 1:5",
            "subject": "a still lake or river reflecting the sky",
        },
        "demotivator": {"subject": "a lone climber reaching a summit at dawn"},
        "background": {"subject": "a vast futuristic city at dusk seen from a high vantage point"},
    }
    return contexts.get(job_id, {})


def build_graph(job_id: str, values: dict, seed: int) -> dict:
    """The gemma-only graph for one preview. Raises ConfigError on a bad template."""
    key = INSTRUCTION_KEY.get(job_id)
    if key is None:
        raise jobcfg.ConfigError(f"{job_id} has no prompt to preview")

    schema = jobcfg.load_schema(job_id)
    merged = {**jobcfg.defaults(job_id), **values}
    jobcfg.validate(schema, {key: merged[key]})

    try:
        prompt = merged[key].format(**sample_context(job_id))
    except (KeyError, IndexError, ValueError) as e:
        raise jobcfg.ConfigError(f"{key}: template did not format ({e})") from e

    return {
        "clip": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": merged.get("gemma", "gemma4_e4b_it_fp8_scaled.safetensors"),
            "type": "ideogram4", "device": "default"}},
        "gen": {"class_type": "TextGenerate", "inputs": {
            "clip": ["clip", 0], "prompt": prompt,
            "max_length": MAX_LENGTH.get(job_id, 512),
            "sampling_mode": "on", "sampling_mode.temperature": 1.0,
            "sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95,
            "sampling_mode.min_p": 0.05, "sampling_mode.repetition_penalty": 1.05,
            "sampling_mode.seed": seed, "thinking": False,
            "use_default_template": True}},
        "out": {"class_type": "PreviewAny", "inputs": {"source": ["gen", 0]}},
    }


def submit(graph: dict, timeout: int = 30) -> str:
    body = json.dumps({"prompt": graph}).encode()
    req = urllib.request.Request(f"{SERVER}/prompt", data=body,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))["prompt_id"]


def fetch(pid: str, timeout: int = 30) -> dict | None:
    with urllib.request.urlopen(f"{SERVER}/history/{pid}", timeout=timeout) as fh:
        history = json.load(fh)
    if pid not in history:
        return None
    status = history[pid]["status"]
    if status.get("status_str") == "error":
        raise RuntimeError("ComfyUI reported an error running the preview")
    return history[pid]["outputs"] if status.get("completed") else None
```

- [ ] **Step 4: Add the endpoint to `scripts/panel_server.py`**

```python
from scripts import panel_preview

PREVIEW_POLL_SECONDS = 5
PREVIEW_MAX_WAIT = 180  # gemma alone is fast; this only matters behind a busy queue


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
    except OSError as e:
        return _err(f"ComfyUI is not reachable at {panel_preview.SERVER} ({e})", 502)

    waited = 0
    while waited < PREVIEW_MAX_WAIT:
        await asyncio.sleep(PREVIEW_POLL_SECONDS)
        waited += PREVIEW_POLL_SECONDS
        try:
            outputs = await asyncio.to_thread(panel_preview.fetch, pid)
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
```

Add `import random` to the imports and register the route:

```python
        web.post("/api/jobs/{job_id}/preview", post_preview),
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `cd /Users/nterlace/Apps/ComfyUI && venv/bin/pytest tests-unit/scripts_test/ -v`
Expected: PASS.

- [ ] **Step 6: Lint and commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
ruff check scripts/panel_preview.py scripts/panel_server.py tests-unit/scripts_test/panel_preview_test.py
git add scripts/panel_preview.py scripts/panel_server.py tests-unit/scripts_test/panel_preview_test.py
git commit -m "feat: dry-run a job's prompt without queueing a render

Submits only the CLIPLoader/TextGenerate/PreviewAny sub-graph, so an
instruction edit gets feedback in seconds rather than the 20-80 minutes a
full run can take."
```

---

### Task 11: Front end — shell, job list, activity

**Files:**
- Modify: `panel/index.html`
- Create: `panel/style.css`, `panel/app.js`

**Interfaces:**
- Consumes: `GET /api/jobs`, `/log`, `/log/stream`, `/outputs`, `POST /action`.
- Produces: globals `PanelAPI` (fetch wrappers) and `renderActivity(job)`, used by Task 12.

- [ ] **Step 1: Write the page shell**

Replace `panel/index.html`:

```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ComfyUI Job Panel</title>
  <link rel="stylesheet" href="/static/style.css">
</head>
<body>
  <aside id="rail">
    <h1>Jobs</h1>
    <ul id="job-list"></ul>
    <p id="rail-note">127.0.0.1:8199</p>
  </aside>
  <main id="main">
    <header>
      <h2 id="job-title">Select a job</h2>
      <nav id="tabs" hidden>
        <button data-tab="prompt">Prompt</button>
        <button data-tab="settings">Settings</button>
        <button data-tab="schedule">Schedule</button>
        <button data-tab="activity" class="active">Activity</button>
      </nav>
    </header>
    <div id="toast" hidden></div>
    <section id="panel-prompt" class="tab" hidden></section>
    <section id="panel-settings" class="tab" hidden></section>
    <section id="panel-schedule" class="tab" hidden></section>
    <section id="panel-activity" class="tab"></section>
  </main>
  <script src="/static/app.js"></script>
</body>
</html>
```

- [ ] **Step 2: Write the stylesheet**

Create `panel/style.css`, reusing the token palette from the Ideogram guide so the two pages look like one system:

```css
:root {
  --bg: #0f0f12; --surface: #18181f; --surface2: #1e1e28; --border: #2a2a35;
  --accent: #7c6af7; --accent2: #4ecdc4; --warn: #f4a261; --danger: #e76f51;
  --success: #57cc99; --text: #e8e8f0; --muted: #888898; --code-bg: #12121a;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  background: var(--bg); color: var(--text); display: flex; min-height: 100vh;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 15px; line-height: 1.6;
}
#rail {
  width: 240px; flex: none; background: var(--surface); padding: 20px 0;
  border-right: 1px solid var(--border); display: flex; flex-direction: column;
}
#rail h1 { font-size: 13px; text-transform: uppercase; letter-spacing: .08em;
  color: var(--muted); padding: 0 20px 12px; }
#job-list { list-style: none; flex: 1; }
#job-list li {
  padding: 10px 20px; cursor: pointer; display: flex; align-items: center; gap: 10px;
  border-left: 3px solid transparent;
}
#job-list li:hover { background: var(--surface2); }
#job-list li.active { background: var(--surface2); border-left-color: var(--accent); }
#job-list .job-name { flex: 1; }
#rail-note { padding: 12px 20px 0; color: var(--muted); font-size: 12px;
  font-family: ui-monospace, monospace; }
.dot { width: 8px; height: 8px; border-radius: 50%; flex: none; background: var(--muted); }
.dot.up { background: var(--success); }
.dot.down { background: var(--muted); }
.dot.error { background: var(--danger); }
#main { flex: 1; padding: 24px 32px 80px; min-width: 0; }
header { border-bottom: 1px solid var(--border); margin-bottom: 20px; }
#job-title { font-size: 22px; margin-bottom: 12px; }
#tabs { display: flex; gap: 4px; }
#tabs button {
  background: none; border: none; color: var(--muted); padding: 8px 14px;
  cursor: pointer; font-size: 14px; border-bottom: 2px solid transparent;
}
#tabs button.active { color: var(--text); border-bottom-color: var(--accent); }
.card { background: var(--surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 16px; margin-bottom: 16px; }
.card h3 { font-size: 13px; text-transform: uppercase; letter-spacing: .06em;
  color: var(--muted); margin-bottom: 12px; }
label { display: block; margin-bottom: 16px; }
label .name { display: block; font-weight: 600; margin-bottom: 4px; }
label .help { display: block; color: var(--muted); font-size: 13px; margin-bottom: 6px; }
input[type=text], input[type=number], textarea, select {
  width: 100%; background: var(--code-bg); color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px;
  font-size: 14px; font-family: inherit;
}
textarea { font-family: ui-monospace, monospace; font-size: 13px; line-height: 1.5;
  resize: vertical; }
button.action {
  background: var(--surface2); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 8px 14px; cursor: pointer; font-size: 14px;
  margin-right: 8px;
}
button.action:hover { border-color: var(--accent); }
button.action.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
button.action.danger:hover { border-color: var(--danger); color: var(--danger); }
button.action:disabled { opacity: .5; cursor: default; }
pre.log {
  background: var(--code-bg); border: 1px solid var(--border); border-radius: 6px;
  padding: 12px; max-height: 380px; overflow: auto; font-size: 12px;
  font-family: ui-monospace, monospace; white-space: pre-wrap; word-break: break-word;
}
.thumbs { display: flex; gap: 12px; flex-wrap: wrap; }
.thumbs img { height: 160px; border-radius: 6px; border: 1px solid var(--border); }
#toast {
  position: fixed; right: 24px; bottom: 24px; max-width: 460px; padding: 12px 16px;
  border-radius: 8px; background: var(--surface2); border: 1px solid var(--border);
  z-index: 50; white-space: pre-wrap;
}
#toast.ok { border-color: var(--success); }
#toast.err { border-color: var(--danger); }
.status-line { display: flex; gap: 20px; color: var(--muted); font-size: 13px;
  font-family: ui-monospace, monospace; margin-bottom: 12px; }
.list-rows { display: flex; flex-direction: column; gap: 6px; }
.list-row { display: flex; gap: 8px; }
.list-row input { flex: 1; }
.warn { color: var(--warn); }
</style>
```

Remove the stray trailing `</style>` — the file is pure CSS.

- [ ] **Step 3: Write the app shell and activity tab**

Create `panel/app.js`:

```js
'use strict';

const PanelAPI = {
  async get(path) {
    const r = await fetch(path);
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || r.statusText);
    return body;
  },
  async send(method, path, payload) {
    const r = await fetch(path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || r.statusText);
    return body;
  },
  jobs: () => PanelAPI.get('/api/jobs'),
  schema: (id) => PanelAPI.get(`/api/jobs/${id}/schema`),
  config: (id) => PanelAPI.get(`/api/jobs/${id}/config`),
  saveConfig: (id, values) => PanelAPI.send('PUT', `/api/jobs/${id}/config`, values),
  schedule: (id) => PanelAPI.get(`/api/jobs/${id}/schedule`),
  previewSchedule: (id, model) => PanelAPI.send('POST', `/api/jobs/${id}/schedule/preview`, model),
  saveSchedule: (id, model) => PanelAPI.send('PUT', `/api/jobs/${id}/schedule`, model),
  action: (id, action) => PanelAPI.send('POST', `/api/jobs/${id}/action`, { action }),
  logs: (id, lines = 200) => PanelAPI.get(`/api/jobs/${id}/log?lines=${lines}`),
  outputs: (id, n = 6) => PanelAPI.get(`/api/jobs/${id}/outputs?n=${n}`),
  previewPrompt: (id, values) => PanelAPI.send('POST', `/api/jobs/${id}/preview`, values),
};

const state = { jobs: [], current: null, tab: 'activity', stream: null };

const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (v !== null && v !== false) node.setAttribute(k, v);
  }
  for (const kid of kids.flat()) {
    if (kid) node.append(kid.nodeType ? kid : document.createTextNode(kid));
  }
  return node;
};

let toastTimer = null;
function toast(message, kind = 'ok') {
  const box = document.getElementById('toast');
  box.textContent = message;
  box.className = kind;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.hidden = true; }, kind === 'err' ? 9000 : 4000);
}

function dotClass(status) {
  if (!status.loaded) return 'dot down';
  if (status.last_exit) return 'dot error';
  return 'dot up';
}

async function refreshJobs() {
  const { jobs } = await PanelAPI.jobs();
  state.jobs = jobs;
  const list = document.getElementById('job-list');
  list.replaceChildren(...jobs.map((job) => el('li', {
    class: job.id === state.current?.id ? 'active' : '',
    onclick: () => selectJob(job.id),
  },
    el('span', { class: dotClass(job.status) }),
    el('span', { class: 'job-name', text: job.title }),
  )));
  if (state.current) {
    state.current = jobs.find((j) => j.id === state.current.id) || state.current;
  }
}

function job() { return state.current; }

async function selectJob(id) {
  state.current = state.jobs.find((j) => j.id === id);
  document.getElementById('job-title').textContent = state.current.title;
  document.getElementById('tabs').hidden = false;
  for (const button of document.querySelectorAll('#tabs button')) {
    const usable = button.dataset.tab === 'activity'
      || (button.dataset.tab === 'schedule' ? state.current.schedule_editable : state.current.editable);
    button.disabled = !usable;
    button.style.display = usable ? '' : 'none';
  }
  await refreshJobs();
  await showTab(state.current.editable ? 'prompt' : 'activity');
}

async function showTab(name) {
  state.tab = name;
  for (const button of document.querySelectorAll('#tabs button')) {
    button.classList.toggle('active', button.dataset.tab === name);
  }
  for (const section of document.querySelectorAll('.tab')) section.hidden = true;
  const target = document.getElementById(`panel-${name}`);
  target.hidden = false;
  target.replaceChildren(el('p', { class: 'help', text: 'Loading…' }));
  try {
    if (name === 'activity') await renderActivity(target);
    else if (name === 'prompt') await renderFields(target, 'prompt');
    else if (name === 'settings') await renderFields(target, 'settings');
    else if (name === 'schedule') await renderSchedule(target);
  } catch (e) {
    target.replaceChildren(el('p', { class: 'warn', text: e.message }));
  }
}

async function renderActivity(root) {
  const current = job();
  const [logs, outputs] = await Promise.all([
    PanelAPI.logs(current.id),
    current.has_outputs ? PanelAPI.outputs(current.id) : Promise.resolve({ outputs: [] }),
  ]);
  const status = current.status;

  const controls = el('div', { class: 'card' },
    el('h3', { text: 'Control' }),
    el('div', { class: 'status-line' },
      el('span', { text: `label ${current.label}` }),
      el('span', { text: `loaded ${status.loaded}` }),
      el('span', { text: `pid ${status.pid ?? '-'}` }),
      el('span', { text: `last exit ${status.last_exit ?? '-'}` }),
    ),
    ...['run', 'start', 'stop', 'reload'].map((action) => el('button', {
      class: `action${action === 'run' ? ' primary' : ''}${action === 'stop' ? ' danger' : ''}`,
      onclick: async (ev) => {
        ev.target.disabled = true;
        try {
          await PanelAPI.action(current.id, action);
          toast(`${action} sent to ${current.title}`);
          await refreshJobs();
          await showTab('activity');
        } catch (e) {
          toast(e.message, 'err');
          ev.target.disabled = false;
        }
      },
      text: action,
    })),
  );

  const logCards = logs.files.map((file) => el('div', { class: 'card' },
    el('h3', { text: file.name }),
    el('pre', { class: 'log', text: file.text || '(empty)' }),
  ));

  const thumbs = outputs.outputs.length
    ? el('div', { class: 'card' },
        el('h3', { text: 'Recent output' }),
        el('div', { class: 'thumbs' }, outputs.outputs.map((o) => el('img', {
          src: `/api/jobs/${current.id}/outputs/${encodeURIComponent(o.name)}`,
          alt: o.name, title: o.name, loading: 'lazy',
        }))))
    : null;

  root.replaceChildren(controls, thumbs, ...logCards);
}

document.addEventListener('DOMContentLoaded', async () => {
  for (const button of document.querySelectorAll('#tabs button')) {
    button.addEventListener('click', () => showTab(button.dataset.tab));
  }
  await refreshJobs();
  setInterval(refreshJobs, 10000);
});
```

`renderFields` and `renderSchedule` arrive in Task 12; until then those tabs show their error text, which is expected.

- [ ] **Step 4: Verify by hand**

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python scripts/panel_server.py
```

Open `http://127.0.0.1:8199`. Expect: five jobs in the rail with status dots, Activity showing status, four buttons, log tails, and thumbnails for the three generators. Click **run** on gallery — it is the cheapest job to kickstart. Then `Ctrl-C`.

- [ ] **Step 5: Confirm the server refuses to be reachable off-host**

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python scripts/panel_server.py &
sleep 2
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8199/
curl -s -o /dev/null -w '%{http_code}\n' --max-time 3 "http://$(ipconfig getifaddr en0 2>/dev/null || echo 127.0.0.1):8199/" || echo "refused (expected)"
kill %1
```

Expected: `200` for loopback; connection refused for the LAN address.

- [ ] **Step 6: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add panel/
git commit -m "feat: panel front end shell, job rail, and activity tab

No build step and no external requests: plain HTML, CSS, and JS reusing
the Ideogram guide's token palette."
```

---

### Task 12: Front end — schema-driven forms and the schedule editor

**Files:**
- Modify: `panel/app.js`

**Interfaces:**
- Consumes: `PanelAPI`, `el`, `toast`, `job` from Task 11.
- Produces: `renderFields(root, group)` and `renderSchedule(root)`, called by `showTab`.

- [ ] **Step 1: Add the field renderers**

Append to `panel/app.js`:

```js
// --- schema-driven forms -----------------------------------------------------
// Adding a knob to a job is a schema edit plus a CFG.get in the driver. Nothing
// below names a specific field.

const PROMPT_TYPES = new Set(['template']);

function fieldInput(field, value) {
  const current = value === undefined ? field.default : value;

  if (field.type === 'template' || field.type === 'text') {
    return el('textarea', { rows: field.rows || 8 }, String(current ?? ''));
  }
  if (field.type === 'int' || field.type === 'float') {
    return el('input', {
      type: 'number', value: current ?? '',
      min: field.min ?? false, max: field.max ?? false,
      step: field.step || (field.type === 'float' ? '0.01' : '1'),
    });
  }
  if (field.type === 'bool') {
    return el('input', { type: 'checkbox', ...(current ? { checked: 'checked' } : {}) });
  }
  if (field.type === 'multiselect') {
    return el('div', { class: 'list-rows' }, field.options.map((option) => el('label', {},
      el('input', {
        type: 'checkbox', 'data-option': option,
        ...((current || []).includes(option) ? { checked: 'checked' } : {}),
      }),
      ` ${option}`,
    )));
  }
  if (field.type === 'list[str]') {
    const rows = el('div', { class: 'list-rows' });
    const addRow = (text) => rows.append(el('div', { class: 'list-row' },
      el('input', { type: 'text', value: text }),
      el('button', {
        class: 'action', text: '−',
        onclick: (ev) => { ev.preventDefault(); ev.target.closest('.list-row').remove(); },
      }),
    ));
    (current || []).forEach(addRow);
    return el('div', {}, rows, el('button', {
      class: 'action', text: '+ add',
      onclick: (ev) => { ev.preventDefault(); addRow(''); },
    }));
  }
  return el('input', { type: 'text', value: current ?? '' });
}

function readInput(field, wrapper) {
  if (field.type === 'template' || field.type === 'text') {
    return wrapper.querySelector('textarea').value;
  }
  if (field.type === 'int') return parseInt(wrapper.querySelector('input').value, 10);
  if (field.type === 'float') return parseFloat(wrapper.querySelector('input').value);
  if (field.type === 'bool') return wrapper.querySelector('input').checked;
  if (field.type === 'multiselect') {
    return [...wrapper.querySelectorAll('input[data-option]')]
      .filter((box) => box.checked).map((box) => box.dataset.option);
  }
  if (field.type === 'list[str]') {
    return [...wrapper.querySelectorAll('.list-row input')]
      .map((input) => input.value.trim()).filter(Boolean);
  }
  return wrapper.querySelector('input').value;
}

async function renderFields(root, group) {
  const current = job();
  const [schema, config] = await Promise.all([
    PanelAPI.schema(current.id), PanelAPI.config(current.id),
  ]);
  const wanted = schema.fields.filter((f) =>
    group === 'prompt'
      ? PROMPT_TYPES.has(f.type) || f.type === 'list[str]'
      : !(PROMPT_TYPES.has(f.type) || f.type === 'list[str]'));

  const wrappers = new Map();
  const card = el('div', { class: 'card' }, el('h3', { text: group }));
  for (const field of wanted) {
    const input = fieldInput(field, config.values[field.key]);
    const wrapper = el('label', {},
      el('span', { class: 'name', text: field.label || field.key }),
      field.help ? el('span', { class: 'help', text: field.help }) : null,
      input);
    wrappers.set(field.key, wrapper);
    card.append(wrapper);
  }

  const collect = () => {
    const values = { ...config.values };
    for (const field of wanted) values[field.key] = readInput(field, wrappers.get(field.key));
    return values;
  };

  const save = el('button', {
    class: 'action primary', text: 'Save',
    onclick: async (ev) => {
      ev.target.disabled = true;
      try {
        await PanelAPI.saveConfig(current.id, collect());
        toast('Saved. Takes effect on the next scheduled run.');
      } catch (e) {
        toast(e.message, 'err');
      }
      ev.target.disabled = false;
    },
  });

  const buttons = el('div', {}, save);
  const output = el('pre', { class: 'log', hidden: 'hidden' });

  if (group === 'prompt') {
    buttons.append(el('button', {
      class: 'action', text: 'Preview prompt',
      onclick: async (ev) => {
        ev.target.disabled = true;
        output.hidden = false;
        output.textContent = 'Asking gemma… (a busy render queue can delay this)';
        try {
          const result = await PanelAPI.previewPrompt(current.id, collect());
          output.textContent = result.parsed
            ? JSON.stringify(result.parsed, null, 2)
            : result.text;
        } catch (e) {
          output.textContent = e.message;
        }
        ev.target.disabled = false;
      },
    }));
  }

  root.replaceChildren(card, buttons, output);
}
```

- [ ] **Step 2: Add the schedule editor**

Append to `panel/app.js`:

```js
// --- schedule ----------------------------------------------------------------

const MODES = [
  { id: 'interval', label: 'Every N minutes' },
  { id: 'daily_at', label: 'Daily at a time' },
  { id: 'hourly_at', label: 'Hourly at a minute' },
  { id: 'times', label: 'Specific times' },
  { id: 'watch', label: 'On file change' },
];

function scheduleForm(model, onChange) {
  const wrap = el('div', {});
  const rebuild = (mode) => {
    const fields = el('div', {});
    const value = (id, fallback) => (model.mode === mode ? (model[id] ?? fallback) : fallback);

    if (mode === 'interval') {
      fields.append(el('label', {}, el('span', { class: 'name', text: 'Minutes' }),
        el('input', { type: 'number', min: '1', id: 'sched-minutes',
          value: Math.round(value('seconds', 3600) / 60) })));
    } else if (mode === 'daily_at') {
      fields.append(el('label', {}, el('span', { class: 'name', text: 'Time' }),
        el('input', { type: 'time', id: 'sched-time', value: value('time', '09:00') })));
    } else if (mode === 'hourly_at') {
      const pause = model.mode === 'hourly_at' ? model.pause : null;
      fields.append(
        el('label', {}, el('span', { class: 'name', text: 'Minute past the hour' }),
          el('input', { type: 'number', min: '0', max: '59', id: 'sched-minute',
            value: value('minute', 0) })),
        el('label', {},
          el('input', { type: 'checkbox', id: 'sched-pause-on',
            ...(pause ? { checked: 'checked' } : {}) }),
          ' Pause for part of the day'),
        el('label', {}, el('span', { class: 'name', text: 'Pause from' }),
          el('input', { type: 'time', id: 'sched-pause-from', value: pause?.from || '20:00' })),
        el('label', {}, el('span', { class: 'name', text: 'Pause until' }),
          el('input', { type: 'time', id: 'sched-pause-to', value: pause?.to || '01:30' })),
        el('p', { class: 'help', text:
          'The window is half-open: a run exactly at the "until" time still happens.' }),
      );
    } else if (mode === 'times') {
      const times = (model.mode === 'times' ? model.times : ['09:00']);
      const rows = el('div', { class: 'list-rows', id: 'sched-times' });
      const addRow = (t) => rows.append(el('div', { class: 'list-row' },
        el('input', { type: 'time', value: t }),
        el('button', { class: 'action', text: '−',
          onclick: (ev) => { ev.preventDefault(); ev.target.closest('.list-row').remove(); } })));
      times.forEach(addRow);
      fields.append(rows, el('button', { class: 'action', text: '+ add time',
        onclick: (ev) => { ev.preventDefault(); addRow('09:00'); } }));
    } else if (mode === 'watch') {
      const paths = (model.mode === 'watch' ? model.paths : ['']);
      const rows = el('div', { class: 'list-rows', id: 'sched-paths' });
      paths.forEach((p) => rows.append(el('div', { class: 'list-row' },
        el('input', { type: 'text', value: p }))));
      fields.append(rows);
    }

    wrap.replaceChildren(
      el('label', {}, el('span', { class: 'name', text: 'Mode' }),
        el('select', { id: 'sched-mode',
          onchange: (ev) => { rebuild(ev.target.value); onChange(); } },
          MODES.map((m) => el('option', {
            value: m.id, ...(m.id === mode ? { selected: 'selected' } : {}),
          }, m.label)))),
      fields,
    );
    wrap.addEventListener('input', onChange);
  };
  rebuild(MODES.some((m) => m.id === model.mode) ? model.mode : 'daily_at');
  return wrap;
}

function readSchedule() {
  const mode = document.getElementById('sched-mode').value;
  if (mode === 'interval') {
    return { mode, seconds: parseInt(document.getElementById('sched-minutes').value, 10) * 60 };
  }
  if (mode === 'daily_at') {
    return { mode, time: document.getElementById('sched-time').value };
  }
  if (mode === 'hourly_at') {
    const on = document.getElementById('sched-pause-on').checked;
    return {
      mode,
      minute: parseInt(document.getElementById('sched-minute').value, 10),
      pause: on ? {
        from: document.getElementById('sched-pause-from').value,
        to: document.getElementById('sched-pause-to').value,
      } : null,
    };
  }
  if (mode === 'times') {
    return { mode, times: [...document.querySelectorAll('#sched-times input')].map((i) => i.value) };
  }
  return {
    mode: 'watch',
    paths: [...document.querySelectorAll('#sched-paths input')].map((i) => i.value.trim()).filter(Boolean),
  };
}

async function renderSchedule(root) {
  const current = job();
  const info = await PanelAPI.schedule(current.id);

  if (!info.editable) {
    root.replaceChildren(el('div', { class: 'card' },
      el('h3', { text: 'Schedule' }),
      el('p', { class: 'warn', text:
        `This schedule is not editable from the panel (mode: ${info.schedule.mode}).` }),
      el('pre', { class: 'log', text: info.schedule.raw || info.preview || '' })));
    return;
  }

  const preview = el('pre', { class: 'log', text: info.preview });
  const refreshPreview = async () => {
    try {
      const result = await PanelAPI.previewSchedule(current.id, readSchedule());
      preview.textContent = result.preview;
      preview.classList.remove('warn');
    } catch (e) {
      preview.textContent = e.message;
      preview.classList.add('warn');
    }
  };

  const form = scheduleForm(info.schedule, refreshPreview);

  const save = el('button', {
    class: 'action primary', text: 'Save and reload job',
    onclick: async (ev) => {
      const model = readSchedule();
      if (!window.confirm(
        `Rewrite ${current.label}.plist and reload the job?\n\n` +
        `The previous plist is backed up first, and restored if launchctl ` +
        `rejects the new one.`)) return;
      ev.target.disabled = true;
      try {
        await PanelAPI.saveSchedule(current.id, model);
        toast('Schedule applied and job reloaded.');
        await refreshJobs();
        await showTab('schedule');
      } catch (e) {
        toast(e.message, 'err');
        ev.target.disabled = false;
      }
    },
  });

  root.replaceChildren(
    el('div', { class: 'card' }, el('h3', { text: 'Schedule' }), form),
    el('div', { class: 'card' }, el('h3', { text: 'Generated plist' }), preview),
    save,
  );
}
```

- [ ] **Step 2b: Fix the `el` helper for `<option>` and checkbox children**

`el` sets attributes from an object and appends everything else. `selected` and `checked` are set as attributes above, which works for initial render. No change needed — verify in Step 3 that a reopened Settings tab shows the previously saved checkbox states.

- [ ] **Step 3: Verify by hand — settings**

```bash
cd /Users/nterlace/Apps/ComfyUI && venv/bin/python scripts/panel_server.py
```

At `http://127.0.0.1:8199`:
1. Binary Veritas → Settings → set **Max attempts** to 5 → Save. Confirm `cat jobs/ideogram/config.json` shows `{"max_attempts": 5}`.
2. Reload the page, reopen Settings, confirm it still reads 5.
3. Prompt tab → delete `{subject}` from the instruction → Save. Expect a red toast naming the missing placeholder, and `config.json` unchanged.
4. Prompt tab → **Preview prompt**. Expect scene JSON within seconds if ComfyUI is idle. If the queue is busy, expect the 504 message rather than a hang.
5. Reset: `venv/bin/python -c "import scripts.jobcfg as j; j.save('ideogram', {})"`.

- [ ] **Step 4: Verify by hand — schedule**

1. Demotivator → Schedule. Confirm it loads as **Hourly at minute 30** with the pause on, 20:00 to 01:30, and the generated XML shows 19 `<dict>` entries.
2. Change the minute to 35, confirm the preview updates to 19 entries at `<integer>35</integer>`.
3. Save. Confirm all three agree:

```bash
cd /Users/nterlace/Apps/ComfyUI
grep -c "<dict><key>Hour" launchd/com.binaryveritas.demotivator.plist
diff launchd/com.binaryveritas.demotivator.plist ~/Library/LaunchAgents/com.binaryveritas.demotivator.plist && echo "copies match"
launchctl print gui/$(id -u)/com.binaryveritas.demotivator | grep -A3 "start calendar"
grep -c "RAM" launchd/com.binaryveritas.demotivator.plist   # the comment survived
```

Expected: `19`, `copies match`, launchctl showing the new minute, and the comment still present.

4. Change it back to 30 and save. Confirm the plist is byte-identical to what git has:

```bash
cd /Users/nterlace/Apps/ComfyUI && git diff --stat launchd/com.binaryveritas.demotivator.plist
```

Expected: no output. **If this shows a diff, the Task 5 round-trip guarantee is broken — stop and fix `render_trigger` rather than committing the churn.**

5. ComfyUI Server → confirm the Schedule tab is hidden entirely.

- [ ] **Step 5: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add panel/app.js
git commit -m "feat: schema-driven settings forms and the schedule editor

Forms are generated from schema.json, so a new knob needs no panel code.
The schedule tab shows the compiled plist XML before the save that
rewrites a running job."
```

---

### Task 13: Panel launchd agent, jobctl registration, and docs

**Files:**
- Create: `launchd/com.binaryveritas.panel.plist`
- Modify: `scripts/jobctl.sh` (JOBS array ~line 40, `logs_for` ~line 47)
- Create: `docs/job-panel.md`
- Modify: `CLAUDE.md`, `docs/PROJECTS_SUMMARY.md`

**Interfaces:**
- Consumes: `scripts/panel_server.py` from Task 7.
- Produces: the `com.binaryveritas.panel` launchd job, resolvable as `jobctl <panel>`.

- [ ] **Step 1: Write the agent plist**

Create `launchd/com.binaryveritas.panel.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!--
  The job control panel, on http://127.0.0.1:8199.

  KeepAlive because it is a server, not a scheduled task. It writes plists and
  runs launchctl, so it binds loopback ONLY — see scripts/panel_server.py. Do
  not add an argument that changes the bind address.
-->
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.binaryveritas.panel</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/nterlace/Apps/ComfyUI/venv/bin/python</string>
        <string>/Users/nterlace/Apps/ComfyUI/scripts/panel_server.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/nterlace/Apps/ComfyUI</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/bin:/bin:/usr/sbin:/sbin</string>
        <key>HOME</key>
        <string>/Users/nterlace</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>30</integer>
    <key>StandardOutPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/panel.out.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/nterlace/Apps/ComfyUI/logs/panel.err.log</string>
</dict>
</plist>
```

- [ ] **Step 2: Register with jobctl**

In `scripts/jobctl.sh`, add to the `JOBS` array after `com.binaryveritas.gallery`:

```bash
  com.binaryveritas.panel
```

and add a case to `logs_for()`:

```bash
    com.binaryveritas.panel)
      echo "${COMFY_DIR}/logs/panel.out.log ${COMFY_DIR}/logs/panel.err.log" ;;
```

Note: `resolve()` matches on substring, and no other label contains `panel`, so `jobctl tail panel` is unambiguous.

- [ ] **Step 3: Install and load the agent**

```bash
cd /Users/nterlace/Apps/ComfyUI
cp launchd/com.binaryveritas.panel.plist ~/Library/LaunchAgents/
plutil -lint ~/Library/LaunchAgents/com.binaryveritas.panel.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.binaryveritas.panel.plist
sleep 3
bash scripts/jobctl.sh list
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8199/api/jobs
```

Expected: `jobctl list` shows `com.binaryveritas.panel` as loaded with a pid, and curl returns `200`.

- [ ] **Step 4: Add the runbook**

Create `docs/job-panel.md`:

```markdown
# Job Panel

One page at **http://127.0.0.1:8199** controlling the prompt, settings, and
schedule of every scheduled ComfyUI job on this Mac.

Run by `com.binaryveritas.panel` (KeepAlive). Operate it like any other job:
`jobctl status panel`, `jobctl tail panel -f`, `jobctl reload panel`.

## What it edits

| Surface | Stored in | Takes effect |
|---|---|---|
| Prompt and settings | `jobs/<id>/config.json` | next scheduled run — launchd spawns a fresh process each time |
| Schedule | `launchd/<label>.plist` and `~/Library/LaunchAgents/<label>.plist` | immediately; the job is booted out and back in |

Only keys that differ from the driver's own default are stored. Deleting a
`config.json` restores every default:

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/python -c "import scripts.jobcfg as j; j.save('ideogram', {})"
```

## If something goes wrong

The panel cannot break a render job. Every driver reads its config through
`jobcfg.load`, which returns `{}` on a missing, unparseable, or invalid file and
falls back to the literal defaults still present in the source. Worst case,
delete `jobs/*/config.json` and every job runs exactly as it did before the
panel existed.

Backups of everything the panel overwrites:

- `logs/panel/config-backups/<job>.<timestamp>.json`
- `logs/panel/plist-backups/<label>.<timestamp>.plist`

To restore a schedule by hand:

```bash
cd /Users/nterlace/Apps/ComfyUI
cp logs/panel/plist-backups/com.binaryveritas.demotivator.<ts>.plist \
   launchd/com.binaryveritas.demotivator.plist
cp launchd/com.binaryveritas.demotivator.plist ~/Library/LaunchAgents/
bash scripts/jobctl.sh reload demotivator
```

## Editing an instruction

The instruction fields are `str.format` templates and the panel validates them
on save. Two rules:

- **Double every literal brace.** The embedded JSON example must be written
  `{{"high_level_description": ...}}`. A single brace is rejected.
- **Use only the placeholders the job supplies.** Binary Veritas passes
  `{quote}`, `{source}`, and `{subject}`; Demotivator and Background pass
  `{subject}` only. All of them must appear.

**Preview prompt** on the Prompt tab runs the instruction through gemma and
shows the scene JSON without queueing an image — seconds, versus the 20–80
minutes a full Binary Veritas run can take. It shares the ComfyUI queue, so it
waits behind an in-progress render.

## Security

The panel writes `~/Library/LaunchAgents` and runs `launchctl`. It has no
authentication and is safe only because it binds `127.0.0.1`. Do not change the
bind address, and do not put it behind a tunnel or reverse proxy without adding
authentication first.

## Not covered

Editing the quote and caption banks (`scripts/bv_quotes.py`,
`scripts/demo_quotes.py`) and the ContentOps bridge jobs. See the follow-ups in
`docs/superpowers/specs/2026-08-17-comfyui-job-panel-design.md`.
```

- [ ] **Step 5: Cross-reference from the existing docs**

Add to `docs/PROJECTS_SUMMARY.md` under the Binary Veritas scheduling table, a new row:

```markdown
| `com.binaryveritas.panel` | RunAtLoad + KeepAlive | Job control panel on 127.0.0.1:8199 — prompt, settings, schedule for every job (`docs/job-panel.md`) |
```

Add to `CLAUDE.md` under Commands:

```markdown
### Scheduled jobs
```bash
bash scripts/jobctl.sh list          # every launchd job on this Mac
open http://127.0.0.1:8199           # job panel: prompt, settings, schedule
```

Job settings live in `jobs/<id>/config.json`, validated against
`jobs/<id>/schema.json`. Drivers read them via `scripts/jobcfg.py` and keep
their literal defaults as fallbacks, so an absent config changes nothing.
Schedules live in `launchd/*.plist`; the panel writes both the repo copy and the
`~/Library/LaunchAgents` copy. See `docs/job-panel.md`.
```

- [ ] **Step 6: Run the full test suite**

```bash
cd /Users/nterlace/Apps/ComfyUI
venv/bin/pytest tests-unit/scripts_test/ -v
ruff check .
```

Expected: all PASS, ruff clean.

- [ ] **Step 7: Verify the whole system end to end**

```bash
cd /Users/nterlace/Apps/ComfyUI
bash scripts/jobctl.sh list
git status --short launchd/          # must be clean: no schedule churn
curl -s http://127.0.0.1:8199/api/jobs | venv/bin/python -m json.tool | head -30
```

Expected: six Binary Veritas jobs listed, `launchd/` clean apart from the new panel plist, and the API returning all five jobs with live status.

- [ ] **Step 8: Commit**

```bash
cd /Users/nterlace/Apps/ComfyUI
git add launchd/com.binaryveritas.panel.plist scripts/jobctl.sh docs/job-panel.md \
        docs/PROJECTS_SUMMARY.md CLAUDE.md
git commit -m "feat: run the job panel as a launchd agent, with runbook

KeepAlive on 127.0.0.1:8199, registered with jobctl so it is operated
like every other job. docs/job-panel.md covers the config/schedule split,
the backup locations, and why the bind address is not negotiable."
```

---

## Self-Review

**Spec coverage.** Every section maps to a task: config layer → 1–3; the `template` field type → 1 (validation) and 2 (declarations); schedule model, renderer formatting rules, and half-open pause window → 4–5; the six-step write path → 6; all nine API rows → 7–10; front end → 11–12; safety invariants → enforced in 1 (`load` never raises, id checks), 6 (lint/backup/rollback), 7 (bind address, allowlist), 9 (output containment); testing → the test in each task plus the manual acceptance in 12; launchd agent and docs → 13.

**Two deliberate deviations from the spec, both corrections made while planning:**

1. The spec originally claimed a byte-identical trigger-block round-trip without saying how. Two different formattings are in use (ideogram's multi-line `<dict>`, demotivator's one-`<dict>`-per-line array), so the spec now pins the renderer's formatting rules and Task 5 tests them. Task 12 Step 4 fails the task if `git diff` on an unedited round-trip is non-empty.
2. The spec did not state the pause window's boundary semantics. It is half-open `[from, to)`, which is what reproduces the current 19 entries; now stated in both documents.

**Type consistency.** `jobcfg.load/load_schema/validate/save/defaults/ConfigError` are used with the same signatures in Tasks 2, 3, 7, and 10. `panel_sched.parse/validate_model/render_trigger/splice/install/ScheduleError/LAUNCH_AGENTS` likewise across 4–8. `apply_render_config(graph, cfg)` is defined and called identically in both poster drivers. `PanelAPI` method names in Task 11 match every call site in Task 12.

**One known rough edge**, called out rather than hidden: Task 11's `el()` helper sets `selected` and `checked` as attributes, which is correct for initial render but would not survive a re-render driven by a changed property. Every re-render in this panel rebuilds from server state, so this is fine as written; a reviewer seeing it flagged in Task 12 Step 2b should verify rather than assume.
