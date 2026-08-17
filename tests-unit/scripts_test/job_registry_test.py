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
    """Every schema key must map to a driver constant (or documented argparse
    default) it actually feeds -- not just the ones this test happens to
    check. This is a drift test with teeth: it used to assert nine of the
    eleven keys and silently skip `prune`, which is why an inert knob (the
    background plist pins --prune 30 explicitly, so a config override could
    never win) went unnoticed. Asserting `set(d) == set(driver_values)` means
    a schema key added without a matching driver hookup fails loudly here
    instead of quietly doing nothing in the panel.
    """
    import scripts.bg_generate as bg
    import scripts.bg_prompt as bp
    import scripts.bg_tiles as bt
    d = jc.defaults("background")
    driver_values = {
        "instruction": bp.INSTRUCTION,
        "subject_pool": bp.SUBJECT_POOL,
        "tile_prompt": bg.TILE_PROMPT,
        "base_width": bg.BASE_W,
        "base_height": bg.BASE_H,
        "tile_poll_tries": bg.TILE_POLL_TRIES,
        "steps": 8,  # bg_generate's --steps argparse default; no named constant
        "denoise": bt.DENOISE_HI,
        "tile": bt.TILE,
        "overlap": bt.OVERLAP,
        "gemma": bp.GEMMA,
    }
    assert set(d) == set(driver_values), (
        "every background schema field must have a corresponding driver "
        "constant here, or an edit to it in the panel silently does nothing"
    )
    for key, expected in driver_values.items():
        assert d[key] == expected, key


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


def test_background_tile_and_overlap_ranges_cannot_overlap():
    """tile_origins (scripts/bg_tiles.py) degenerates when overlap >= tile: it
    returns zero tiles at the boundary and raises ZeroDivisionError just inside
    it. The panel must not let a user pick in-range values that brick the
    render, so the declared bounds alone must guarantee overlap < tile."""
    fields = {f["key"]: f for f in jc.load_schema("background")["fields"]}
    assert fields["overlap"]["max"] < fields["tile"]["min"]
