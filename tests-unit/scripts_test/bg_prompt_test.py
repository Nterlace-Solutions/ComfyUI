"""Unit tests for scripts/bg_prompt.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_prompt_test.py -v
"""
import scripts.bg_prompt as bp


def test_pool_has_enough_entries_to_prevent_convergence():
    """Binary Veritas needed a pool because gemma converges on one template."""
    assert len(bp.SUBJECT_POOL) >= 15


def test_pool_entries_are_unique():
    assert len(set(bp.SUBJECT_POOL)) == len(bp.SUBJECT_POOL)


def test_pool_covers_the_requested_subjects():
    joined = " ".join(bp.SUBJECT_POOL).lower()
    for term in ("space battle", "city", "farmhouse"):
        assert term in joined, f"pool is missing {term!r}"


def test_fallback_is_wordless():
    assert "no text" in bp.FALLBACK.lower()


def test_instruction_forbids_text_and_centre_weighting():
    """The canvas spans a 3x2 monitor wall, so interest must be distributed."""
    lowered = bp.INSTRUCTION.lower()
    assert "no text" in lowered
    assert "centre" in lowered or "center" in lowered


def test_scene_prompt_falls_back_when_gemma_is_unreachable(monkeypatch):
    def boom(graph):
        raise OSError("connection refused")

    monkeypatch.setattr(bp.comfy, "submit", boom)
    assert bp.scene_prompt(1) == bp.FALLBACK


def test_scene_prompt_falls_back_when_gemma_returns_nothing(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(bp.comfy, "poll", lambda pid, **kw: None)
    assert bp.scene_prompt(1) == bp.FALLBACK


def test_scene_prompt_uses_gemma_text_when_available(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(
        bp.comfy, "poll",
        lambda pid, **kw: {"out": {"text": ["  a colossal orbital shipyard at dawn  "]}},
    )
    assert bp.scene_prompt(1) == "a colossal orbital shipyard at dawn"


def test_scene_prompt_rejects_a_suspiciously_short_reply(monkeypatch):
    monkeypatch.setattr(bp.comfy, "submit", lambda graph: "pid")
    monkeypatch.setattr(bp.comfy, "poll", lambda pid, **kw: {"out": {"text": ["ok"]}})
    assert bp.scene_prompt(1) == bp.FALLBACK


def test_scene_prompt_is_deterministic_in_its_subject_choice(monkeypatch):
    """Same seed must pick the same subject, so a run is reproducible."""
    captured = []

    def capture(graph):
        captured.append(graph["gen"]["inputs"]["prompt"])
        raise OSError("stop here")

    monkeypatch.setattr(bp.comfy, "submit", capture)
    bp.scene_prompt(4242)
    bp.scene_prompt(4242)
    assert captured[0] == captured[1]


def test_scene_prompt_accepts_an_explicit_subject(monkeypatch):
    captured = []

    def capture(graph):
        captured.append(graph["gen"]["inputs"]["prompt"])
        raise OSError("stop here")

    monkeypatch.setattr(bp.comfy, "submit", capture)
    bp.scene_prompt(1, subject="a derelict space station")
    assert "a derelict space station" in captured[0]
