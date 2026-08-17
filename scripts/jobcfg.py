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
    except (ValueError, OSError) as e:
        # ValueError covers json.JSONDecodeError and UnicodeDecodeError (e.g.
        # invalid UTF-8 bytes in the file); OSError covers e.g. schema.json
        # being a directory, or unreadable due to permissions. Both are
        # schema problems from the caller's point of view, so they stay a
        # ConfigError rather than leaking a raw stdlib exception.
        raise ConfigError(f"schema for {job_id!r} is unreadable or invalid: {e}") from e
    fields = schema.get("fields")
    if not isinstance(fields, list):
        raise ConfigError(f"schema for {job_id!r} has no 'fields' list")
    for f in fields:
        if "key" not in f:
            raise ConfigError(f"schema for {job_id!r} has a field with no 'key'")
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
    except (ValueError, OSError) as e:
        # ValueError covers json.JSONDecodeError and UnicodeDecodeError (e.g.
        # one invalid byte in config.json) -- both must degrade to defaults,
        # same as a missing or schema-invalid file, never raise.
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
    try:
        tmp.write_text(json.dumps(cleaned, indent=2, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
    finally:
        # On success os.replace already moved tmp to path, so this is a no-op.
        # On any failure (partial write, failed replace) it clears the orphan
        # instead of leaving a `.json.tmp` behind for the next run to trip on.
        tmp.unlink(missing_ok=True)
    return path
