"""Unit tests for scripts/bg_tiles.py.

Run from the ComfyUI root so pytest.ini's `pythonpath = .` makes `scripts`
importable:

    cd /Users/nterlace/Apps/ComfyUI
    venv/bin/pytest tests-unit/scripts_test/bg_tiles_test.py -v
"""
import numpy as np
import pytest

import scripts.bg_tiles as bt

# Lengths worth checking: both real pass geometries, plus awkward cases that
# exercise the rounding and the single-tile path.
LENGTHS = [1440, 2880, 3840, 7680, 1025, 5000]


def test_pass_a_column_origins():
    assert bt.tile_origins(3840, 1024, 128) == [0, 704, 1408, 2112, 2816]


def test_pass_a_row_origins():
    assert bt.tile_origins(1440, 1024, 128) == [0, 416]


def test_pass_b_column_origins():
    assert bt.tile_origins(7680, 1024, 128) == [
        0, 832, 1664, 2496, 3328, 4160, 4992, 5824, 6656
    ]


def test_pass_b_row_origins():
    assert bt.tile_origins(2880, 1024, 128) == [0, 619, 1237, 1856]


def test_image_smaller_than_tile_gives_one_tile_at_zero():
    assert bt.tile_origins(800, 1024, 128) == [0]


def test_image_exactly_tile_sized_gives_one_tile():
    assert bt.tile_origins(1024, 1024, 128) == [0]


@pytest.mark.parametrize("length", LENGTHS)
def test_last_tile_lands_exactly_on_the_edge(length):
    origins = bt.tile_origins(length, 1024, 128)
    assert origins[-1] + 1024 == max(length, 1024)


@pytest.mark.parametrize("length", LENGTHS)
def test_every_pixel_is_covered(length):
    origins = bt.tile_origins(length, 1024, 128)
    covered = np.zeros(max(length, 1024), dtype=bool)
    for o in origins:
        covered[o:o + 1024] = True
    assert covered.all()


@pytest.mark.parametrize("length", LENGTHS)
def test_origins_strictly_increase(length):
    origins = bt.tile_origins(length, 1024, 128)
    assert all(b > a for a, b in zip(origins, origins[1:]))


@pytest.mark.parametrize("length", LENGTHS)
def test_grid_uses_the_minimum_number_of_tiles(length):
    """No wasted tile: one fewer would fail to cover the axis.

    This is the invariant the rejected clamped-stride rule broke. At 3840 wide
    it appended a final tile 128px from its neighbour — a whole extra 91-second
    render for almost identical pixels — even though the tiles already present
    covered the axis. A step floor would be the wrong test for this: pass A's
    rows legitimately step by only 416.
    """
    origins = bt.tile_origins(length, 1024, 128)
    n = len(origins)
    if n == 1:
        return
    if n == 2:
        # A single tile would only suffice if the axis fit inside one.
        assert length > 1024
        return
    # With one fewer tile the required step would exceed tile - overlap, i.e.
    # it would only cover the axis by thinning the overlap below the minimum.
    step_with_one_fewer = (length - 1024) / (n - 2)
    assert step_with_one_fewer > 1024 - 128, (
        f"{n} tiles for {length}: {n - 1} would have sufficed at step "
        f"{step_with_one_fewer:.1f}"
    )


@pytest.mark.parametrize("length", LENGTHS)
def test_overlap_is_never_below_the_nominal_minimum(length):
    """Even distribution should widen overlap, never narrow it below nominal."""
    origins = bt.tile_origins(length, 1024, 128)
    steps = [b - a for a, b in zip(origins, origins[1:])]
    for s in steps:
        assert 1024 - s >= 128 - 1, f"overlap {1024 - s} is below nominal 128"


def test_grid_returns_expected_tile_counts():
    xs, ys = bt.tile_grid(3840, 1440)
    assert (len(xs), len(ys)) == (5, 2)
    xs, ys = bt.tile_grid(7680, 2880)
    assert (len(xs), len(ys)) == (9, 4)


def test_grid_totals_match_the_spec():
    """46 tiles total across both passes."""
    a = np.prod([len(v) for v in bt.tile_grid(3840, 1440)])
    b = np.prod([len(v) for v in bt.tile_grid(7680, 2880)])
    assert (a, b, a + b) == (10, 36, 46)
