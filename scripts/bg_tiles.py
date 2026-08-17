#!/usr/bin/env python3
"""Tile geometry, blending and colour correction for the background generator.

Pure numpy. No network, no PIL, no ComfyUI — everything here tests offline.

The module exists because a 7680x2880 image cannot be diffused in one pass on
this machine, so it is refined as overlapping 1024px tiles and reassembled.
All the arithmetic that can silently produce a subtly wrong image lives here,
where tests can pin it down.
"""
from math import ceil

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
