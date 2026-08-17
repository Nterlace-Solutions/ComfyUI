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


# ── Task 3: feather weights and blending ────────────────────────────────────


def test_edge_fades_use_actual_neighbour_overlap_not_nominal():
    """Even distribution makes real overlap exceed the nominal 128.

    Pass B columns step by 832, so real overlap is 192. Using the real value
    gives a wider, smoother transition for free.
    """
    origins = bt.tile_origins(7680, 1024, 128)
    fades = bt.edge_fades(origins, 7680, 1024)
    assert fades[0] == (0, 192), "first tile has no left neighbour"
    assert fades[-1] == (192, 0), "last tile has no right neighbour"
    assert fades[4] == (192, 192), "interior tiles fade both ways"


def test_edge_fades_handle_heavy_overlap():
    """Pass A rows overlap by 608px on a 1024 tile — correct, if extreme."""
    origins = bt.tile_origins(1440, 1024, 128)
    assert bt.edge_fades(origins, 1440, 1024) == [(0, 608), (608, 0)]


def test_ramp_is_strictly_positive_everywhere():
    """Guarantees the accumulator never divides by zero."""
    w = bt.edge_ramp(1024, 192, 192)
    assert w.shape == (1024,)
    assert (w > 0).all()
    assert w.dtype == np.float32


def test_ramp_rises_and_falls_monotonically():
    w = bt.edge_ramp(1024, 192, 192)
    assert (np.diff(w[:192]) > 0).all(), "left fade must rise"
    assert (np.diff(w[-192:]) < 0).all(), "right fade must fall"
    assert np.allclose(w[192:-192], 1.0), "interior weight is flat 1.0"


def test_ramp_without_fades_is_all_ones():
    assert np.allclose(bt.edge_ramp(1024, 0, 0), 1.0)


def test_ramp_clips_fades_that_would_overlap_each_other():
    """A tile narrower than its two fades must not produce a negative slice."""
    w = bt.edge_ramp(100, 80, 80)
    assert w.shape == (100,)
    assert (w > 0).all()


def test_tile_weight_is_the_outer_product_of_both_ramps():
    w = bt.tile_weight((192, 192), (405, 0), 1024, 1024)
    assert w.shape == (1024, 1024)
    assert (w > 0).all()
    expected = np.outer(bt.edge_ramp(1024, 405, 0), bt.edge_ramp(1024, 192, 192))
    assert np.allclose(w, expected)


def _identity_reassemble(width, height, source):
    """Split `source` into tiles and blend them back with no transform."""
    xs, ys = bt.tile_grid(width, height)
    fx = bt.edge_fades(xs, width, bt.TILE)
    fy = bt.edge_fades(ys, height, bt.TILE)
    acc = bt.Accumulator(width, height)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            tile = source[y:y + bt.TILE, x:x + bt.TILE]
            weight = bt.tile_weight(fx[i], fy[j], tile.shape[1], tile.shape[0])
            acc.add(x, y, tile, weight)
    return acc.result()


def test_split_then_blend_reconstructs_the_input():
    """The key test: blending is lossless when refinement is a no-op.

    If this passes, any visible seam in a real run comes from the model, not
    from the assembly maths.
    """
    rng = np.random.default_rng(7)
    source = rng.integers(0, 256, (1440, 3840, 3), dtype=np.uint8)
    out = _identity_reassemble(3840, 1440, source)
    assert out.shape == source.shape
    assert np.abs(out.astype(int) - source.astype(int)).max() <= 1


def test_split_then_blend_reconstructs_a_gradient_exactly():
    """A smooth gradient is where banding would show if weights were wrong."""
    h, w = 2880, 7680
    ramp = np.linspace(0, 255, w, dtype=np.float32)
    source = np.stack([np.repeat(ramp[None, :], h, axis=0)] * 3, axis=-1).astype(np.uint8)
    out = _identity_reassemble(w, h, source)
    assert np.abs(out.astype(int) - source.astype(int)).max() <= 1


def test_accumulated_weight_is_positive_across_the_whole_canvas():
    xs, ys = bt.tile_grid(3840, 1440)
    fx = bt.edge_fades(xs, 3840, bt.TILE)
    fy = bt.edge_fades(ys, 1440, bt.TILE)
    acc = bt.Accumulator(3840, 1440)
    for j, y in enumerate(ys):
        for i, x in enumerate(xs):
            acc.add(x, y, np.zeros((bt.TILE, bt.TILE, 3), np.uint8),
                    bt.tile_weight(fx[i], fy[j], bt.TILE, bt.TILE))
    assert (acc.den > 0).all()


# ── Task 4: drift correction and luma gating ────────────────────────────────


def _mean_saturation(a):
    f = a.astype(np.float32)
    mx, mn = f.max(axis=-1), f.min(axis=-1)
    return float(np.mean(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)))


def test_match_stats_restores_channel_means_and_stds():
    """Each refine pass desaturates ~5.27% and lifts blacks (probed).

    Matching per-channel moments against the tile's own input reverses it.
    """
    rng = np.random.default_rng(11)
    ref = rng.integers(0, 256, (256, 256, 3), dtype=np.uint8)
    # Simulate the measured drift: an affine contraction toward mid grey.
    drifted = np.clip(ref.astype(np.float32) * 0.95 + 6.0, 0, 255).astype(np.uint8)
    fixed = bt.match_stats(drifted, ref)
    for c in range(3):
        assert abs(float(fixed[..., c].mean()) - float(ref[..., c].mean())) < 1.0
        assert abs(float(fixed[..., c].std()) - float(ref[..., c].std())) < 1.0


def test_match_stats_recovers_saturation_loss():
    """Saturation is a cross-channel ratio, so this is the surprising one.

    It works because the drift is a near-pure affine contraction; probing
    measured 105% recovery of a -5.27% loss.
    """
    rng = np.random.default_rng(13)
    ref = rng.integers(20, 240, (256, 256, 3), dtype=np.uint8)
    drifted = np.clip(ref.astype(np.float32) * 0.94 + 8.0, 0, 255).astype(np.uint8)
    before = abs(_mean_saturation(drifted) - _mean_saturation(ref))
    after = abs(_mean_saturation(bt.match_stats(drifted, ref)) - _mean_saturation(ref))
    assert after < before / 2, f"saturation not recovered: {before} -> {after}"


def test_match_stats_handles_a_constant_tile_without_dividing_by_zero():
    flat = np.full((64, 64, 3), 30, dtype=np.uint8)
    ref = np.full((64, 64, 3), 40, dtype=np.uint8)
    out = bt.match_stats(flat, ref)
    assert np.isfinite(out.astype(np.float32)).all()
    assert out.dtype == np.uint8


def test_match_stats_returns_uint8_in_range():
    rng = np.random.default_rng(17)
    ref = rng.integers(0, 256, (32, 32, 3), dtype=np.uint8)
    out = bt.match_stats(rng.integers(0, 256, (32, 32, 3), dtype=np.uint8), ref)
    assert out.dtype == np.uint8
    assert out.min() >= 0 and out.max() <= 255


def test_match_stats_undoes_the_measured_black_lift():
    """Probing measured a +4.53 level pedestal on near-black pixels."""
    ref = np.zeros((64, 64, 3), dtype=np.uint8)
    ref[:32] = 200
    lifted = np.clip(ref.astype(np.float32) + 4.53, 0, 255).astype(np.uint8)
    fixed = bt.match_stats(lifted, ref)
    assert float(fixed[32:].mean()) < float(lifted[32:].mean())


def test_mean_luma_of_known_greys():
    assert bt.mean_luma(np.full((8, 8, 3), 0, np.uint8)) == pytest.approx(0.0)
    assert bt.mean_luma(np.full((8, 8, 3), 255, np.uint8)) == pytest.approx(255.0, abs=0.1)
    assert bt.mean_luma(np.full((8, 8, 3), 128, np.uint8)) == pytest.approx(128.0, abs=0.1)


def test_denoise_gating_at_the_probed_luma_values():
    """Bright tile (L=153) invented 5.8%; dark tile (L=11.7) invented 68.6%."""
    assert bt.denoise_for_luma(153.4) == pytest.approx(0.25)
    assert bt.denoise_for_luma(11.7) == pytest.approx(0.10)


def test_denoise_gating_at_the_thresholds():
    assert bt.denoise_for_luma(60.0) == pytest.approx(0.25)
    assert bt.denoise_for_luma(20.0) == pytest.approx(0.10)
    assert bt.denoise_for_luma(40.0) == pytest.approx(0.175)


def test_denoise_gating_is_monotonic_between_thresholds():
    values = [bt.denoise_for_luma(x) for x in range(0, 256, 5)]
    assert all(b >= a for a, b in zip(values, values[1:]))
    assert min(values) == pytest.approx(0.10)
    assert max(values) == pytest.approx(0.25)


def test_denoise_gating_respects_a_lowered_ceiling():
    """A --denoise below the default must not be raised by the gate."""
    assert bt.denoise_for_luma(200.0, d_hi=0.15) == pytest.approx(0.15)
