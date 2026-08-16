"""Unit tests for scripts/bv_textcheck.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bv_textcheck_test.py -v
"""
from pathlib import Path

import pytest

import scripts.bv_textcheck as tc

FIXTURES = Path(__file__).parent / "fixtures"


def test_flags_corrupted_refusal_card():
    found = tc.foreign_text(FIXTURES / "garbled_dm00283.jpg")
    assert found, "known-bad render must be flagged"
    assert any("senced" in line.lower() for line in found)


@pytest.mark.parametrize(
    "name", ["clean_dm00024.jpg", "clean_dm00290.jpg", "clean_dm00140.jpg"]
)
def test_clean_stamped_renders_pass(name):
    assert tc.foreign_text(FIXTURES / name) == []


@pytest.mark.parametrize(
    "text",
    [
        "Image blocked by safety filter",
        "lmage blocKed bv safetv fiIter",
        "Image senced by forl hactom",
    ],
)
def test_card_template_matches_mangled_variants(text):
    assert tc._is_card(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Remembering to be thankful right after",
        "Seeing what no one else sees while ordinary",
        "Ignoring everything thal matters lo perfect the one thing",
        "Elgrandeartisto.com",
        "GRATITUDE",
    ],
)
def test_card_template_rejects_legitimate_overlay(text):
    assert tc._is_card(text) is False


def test_fails_open_when_tools_missing(monkeypatch):
    monkeypatch.setattr(tc, "_bin", lambda name: None)
    assert tc.foreign_text(FIXTURES / "garbled_dm00283.jpg") == []
