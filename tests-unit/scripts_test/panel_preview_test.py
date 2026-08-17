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
