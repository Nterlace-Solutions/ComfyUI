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
