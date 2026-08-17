"""Unit tests for scripts/bg_contact.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_contact_test.py -v
"""
import pytest
from PIL import Image

import scripts.bg_contact as bc

# Pass B grid on the real target: columns 0, 832, 1664, ...; rows 0, 619, 1237, 1856.
FULL_W, FULL_H = 7680, 2880


def test_cell_labels():
    assert bc.cell_label(0, 0) == "A1"
    assert bc.cell_label(2, 1) == "C2"
    assert bc.cell_label(8, 3) == "I4"


def test_parse_single_cell_matches_the_tile_origin():
    assert bc.parse_region("C2", FULL_W, FULL_H) == (1664, 619, 1024, 1024)


def test_parse_first_cell():
    assert bc.parse_region("A1", FULL_W, FULL_H) == (0, 0, 1024, 1024)


def test_parse_last_cell_stays_inside_the_canvas():
    x, y, w, h = bc.parse_region("I4", FULL_W, FULL_H)
    assert x + w == FULL_W
    assert y + h == FULL_H


def test_parse_is_case_insensitive():
    assert bc.parse_region("c2", FULL_W, FULL_H) == bc.parse_region("C2", FULL_W, FULL_H)


def test_parse_span_is_the_bounding_box_of_both_cells():
    x, y, w, h = bc.parse_region("C2-D3", FULL_W, FULL_H)
    assert (x, y) == (1664, 619)
    assert x + w == 2496 + 1024
    assert y + h == 1237 + 1024


def test_parse_span_accepts_reversed_corners():
    assert bc.parse_region("D3-C2", FULL_W, FULL_H) == bc.parse_region(
        "C2-D3", FULL_W, FULL_H
    )


def test_parse_raw_coordinates():
    assert bc.parse_region("100,200,300,400", FULL_W, FULL_H) == (100, 200, 300, 400)


def test_parse_clamps_raw_coordinates_to_the_canvas():
    assert bc.parse_region("7000,2700,2000,2000", FULL_W, FULL_H) == (
        7000, 2700, 680, 180
    )


def test_parse_rejects_a_column_beyond_the_grid():
    with pytest.raises(ValueError):
        bc.parse_region("Z1", FULL_W, FULL_H)


def test_parse_rejects_a_row_beyond_the_grid():
    with pytest.raises(ValueError):
        bc.parse_region("A9", FULL_W, FULL_H)


def test_parse_rejects_nonsense():
    with pytest.raises(ValueError):
        bc.parse_region("not-a-region", FULL_W, FULL_H)


def test_every_cell_in_the_grid_parses():
    """A1 through I4 must all resolve, since the contact sheet offers them."""
    for col in range(9):
        for row in range(4):
            spec = bc.cell_label(col, row)
            x, y, w, h = bc.parse_region(spec, FULL_W, FULL_H)
            assert w > 0 and h > 0
            assert x + w <= FULL_W and y + h <= FULL_H


def test_contact_sheet_is_written_and_downscaled(tmp_path):
    src = Image.new("RGB", (FULL_W, FULL_H), (40, 60, 90))
    out = bc.contact_sheet(src, tmp_path / "sheet.jpg", long_side=1920)
    assert out.exists()
    sheet = Image.open(out)
    assert sheet.size[0] == 1920
    assert sheet.size[1] == round(FULL_H * 1920 / FULL_W)


def test_contact_sheet_actually_draws_something(tmp_path):
    """A flat input must come back with grid lines and labels on it."""
    src = Image.new("RGB", (FULL_W, FULL_H), (40, 60, 90))
    out = bc.contact_sheet(src, tmp_path / "sheet.jpg", long_side=960)
    colours = Image.open(out).convert("RGB").getcolors(maxcolors=100000)
    assert colours is not None and len(colours) > 1, "sheet is still a flat fill"
