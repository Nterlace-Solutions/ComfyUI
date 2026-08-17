#!/usr/bin/env python3
"""Tile geometry, blending and colour correction for the background generator.

Pure numpy. No network, no PIL, no ComfyUI — everything here tests offline.

The module exists because a 7680x2880 image cannot be diffused in one pass on
this machine, so it is refined as overlapping 1024px tiles and reassembled.
All the arithmetic that can silently produce a subtly wrong image lives here,
where tests can pin it down.
"""
from math import ceil

import numpy as np

TILE = 1024
OVERLAP = 128


def tile_origins(length: int, tile: int = TILE, overlap: int = OVERLAP) -> list[int]:
    """Tile start offsets along one axis, distributed evenly.

    Origins are spaced uniformly so the final tile lands exactly on the edge.
    The obvious alternative — step by a fixed stride, then clamp a final tile
    to `length - tile` — produces a degenerate near-duplicate tile at some
    dimensions. At 3840 wide with tile 1024 and overlap 128 the clamped tile
    would sit 128px from its neighbour, costing a full render for almost
    identical pixels.
    """
    if length <= tile:
        return [0]
    n = ceil((length - tile) / (tile - overlap)) + 1
    step = (length - tile) / (n - 1)
    return [round(i * step) for i in range(n)]


def tile_grid(
    width: int, height: int, tile: int = TILE, overlap: int = OVERLAP
) -> tuple[list[int], list[int]]:
    """Column and row origins for a whole image."""
    return (
        tile_origins(width, tile, overlap),
        tile_origins(height, tile, overlap),
    )


def edge_fades(
    origins: list[int], length: int, tile: int = TILE
) -> list[tuple[int, int]]:
    """Per-tile (fade_lo, fade_hi) widths, measured against actual neighbours.

    Using the real overlap rather than the nominal one matters: even
    distribution makes actual overlap meet or exceed nominal, so the real
    value gives a wider, smoother transition at no cost.
    """
    fades = []
    for i, o in enumerate(origins):
        lo = (origins[i - 1] + tile) - o if i > 0 else 0
        hi = (o + tile) - origins[i + 1] if i + 1 < len(origins) else 0
        fades.append((max(0, lo), max(0, hi)))
    return fades


def edge_ramp(n: int, fade_lo: int, fade_hi: int) -> np.ndarray:
    """1-D blend weights: rise over fade_lo, flat 1.0, fall over fade_hi.

    Endpoints sit strictly inside (0, 1) rather than touching zero. That
    guarantees the accumulator's denominator is positive everywhere, which
    removes the need for an epsilon guard at division time.
    """
    # Never let the two fades overlap each other on a narrow tile.
    if fade_lo + fade_hi > n:
        scale = n / (fade_lo + fade_hi)
        fade_lo = int(fade_lo * scale)
        fade_hi = n - fade_lo
    w = np.ones(n, dtype=np.float32)
    if fade_lo > 0:
        w[:fade_lo] = np.linspace(0.0, 1.0, fade_lo + 2, dtype=np.float32)[1:-1]
    if fade_hi > 0:
        w[n - fade_hi:] = np.linspace(1.0, 0.0, fade_hi + 2, dtype=np.float32)[1:-1]
    return w


def tile_weight(
    fx: tuple[int, int], fy: tuple[int, int], tw: int, th: int
) -> np.ndarray:
    """2-D separable blend weights for one tile, shape (th, tw)."""
    return np.outer(edge_ramp(th, fy[0], fy[1]), edge_ramp(tw, fx[0], fx[1]))


class Accumulator:
    """Weighted-average canvas for reassembling refined tiles.

    Normalising by accumulated weight — rather than assuming the weights sum
    to 1 — is what makes every overlap width correct without special cases,
    including pass A's very heavy 608px row overlap.
    """

    def __init__(self, width: int, height: int):
        self.num = np.zeros((height, width, 3), dtype=np.float32)
        self.den = np.zeros((height, width, 1), dtype=np.float32)

    def add(self, x: int, y: int, tile_rgb: np.ndarray, weight: np.ndarray) -> None:
        h, w = tile_rgb.shape[:2]
        wt = weight[:, :, None]
        self.num[y:y + h, x:x + w] += tile_rgb.astype(np.float32) * wt
        self.den[y:y + h, x:x + w] += wt

    def result(self) -> np.ndarray:
        return np.clip(np.round(self.num / self.den), 0, 255).astype(np.uint8)
