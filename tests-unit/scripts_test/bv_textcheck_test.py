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


def test_warns_on_stderr_when_tools_missing(monkeypatch, capsys):
    # _warned is a module global that latches True after the first warning, so
    # reset it here to keep this test independent of test ordering.
    monkeypatch.setattr(tc, "_warned", False)
    monkeypatch.setattr(tc, "_bin", lambda name: None)
    tc.foreign_text(FIXTURES / "garbled_dm00283.jpg")
    err = capsys.readouterr().err
    assert "WARN bv_textcheck" in err
    assert "tesseract" in err


def test_raw_policy_flags_text_in_scene():
    assert tc.has_any_text(FIXTURES / "rawcrop_garbled.jpg") is True


def test_raw_policy_passes_wordless_scene():
    assert tc.has_any_text(FIXTURES / "rawcrop_clean.jpg") is False


def test_raw_policy_fails_open_when_tools_missing(monkeypatch):
    monkeypatch.setattr(tc, "_bin", lambda name: None)
    assert tc.has_any_text(FIXTURES / "rawcrop_garbled.jpg") is False


def test_cli_exit_0_on_clean_file(capsys):
    assert tc.main(["--check", str(FIXTURES / "clean_dm00024.jpg")]) == 0
    assert capsys.readouterr().out == ""


def test_cli_exit_3_and_prints_offending_line(capsys):
    assert tc.main(["--check", str(FIXTURES / "garbled_dm00283.jpg")]) == 3
    out = capsys.readouterr().out
    assert "FLAG" in out
    assert "senced" in out.lower()


def test_cli_exit_2_when_unchecked(monkeypatch):
    monkeypatch.setattr(tc, "_bin", lambda name: None)
    assert tc.main(["--check", str(FIXTURES / "clean_dm00024.jpg")]) == 2


def test_cli_flags_when_any_file_in_a_batch_is_dirty(capsys):
    argv = [
        "--check",
        str(FIXTURES / "clean_dm00024.jpg"),
        str(FIXTURES / "garbled_dm00283.jpg"),
    ]
    assert tc.main(argv) == 3


def test_cli_usage_error_without_check_flag():
    assert tc.main([str(FIXTURES / "clean_dm00024.jpg")]) == 2
