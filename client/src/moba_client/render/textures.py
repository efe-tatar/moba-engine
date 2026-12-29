"""Procedural 16x16 pixel-art block textures, packed in one atlas.

Generated in code (seeded, so always identical): no image files to ship or license.
"""

from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

TILE = 16
ATLAS_TILES = 8
"""Tiles per atlas row; the atlas is ATLAS_TILES * TILE pixels wide and TILE high."""

type Image = NDArray[np.uint8]


class Tile(IntEnum):
    GRASS_TOP = 0
    GRASS_SIDE = 1
    DIRT = 2
    STONE = 3
    BRICK = 4


def build_atlas() -> Image:
    """RGBA atlas, row 0 = top of the image."""
    rng = np.random.default_rng(1234)
    tiles = {
        Tile.GRASS_TOP: _grass_top(rng),
        Tile.GRASS_SIDE: _grass_side(rng),
        Tile.DIRT: _dirt(rng),
        Tile.STONE: _stone(rng),
        Tile.BRICK: _brick(rng),
    }
    atlas = np.zeros((TILE, TILE * ATLAS_TILES, 4), dtype=np.uint8)
    for tile, rgb in tiles.items():
        atlas[:, tile * TILE : (tile + 1) * TILE, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        atlas[:, tile * TILE : (tile + 1) * TILE, 3] = 255
    return atlas


def tile_uv(tile: Tile) -> tuple[float, float, float, float]:
    """(u0, v0, u1, v1) of a tile, inset by a fraction of a texel to avoid bleeding."""
    inset = 0.01 / (TILE * ATLAS_TILES)
    return (tile / ATLAS_TILES + inset, 0.0, (tile + 1) / ATLAS_TILES - inset, 1.0)


def _noisy(
    rng: np.random.Generator, base: tuple[int, int, int], spread: float
) -> NDArray[np.float64]:
    shade = rng.uniform(-spread, spread, (TILE, TILE, 1))
    return np.array(base, dtype=np.float64) * (1.0 + shade)


def _grass_top(rng: np.random.Generator) -> NDArray[np.float64]:
    img = _noisy(rng, (96, 140, 64), 0.09)
    specks = rng.random((TILE, TILE)) < 0.07
    img[specks] *= 1.15
    return img


def _dirt(rng: np.random.Generator) -> NDArray[np.float64]:
    img = _noisy(rng, (128, 92, 62), 0.14)
    pebbles = rng.random((TILE, TILE)) < 0.06
    img[pebbles] = img[pebbles] * 0.7
    return img


def _grass_side(rng: np.random.Generator) -> NDArray[np.float64]:
    img = _dirt(rng)
    grass = _grass_top(rng)
    for x in range(TILE):
        depth = 3 + int(rng.integers(0, 3))  # jagged fringe hanging over the dirt
        img[:depth, x] = grass[:depth, x]
    return img


def _stone(rng: np.random.Generator) -> NDArray[np.float64]:
    img = _noisy(rng, (122, 122, 126), 0.10)
    cracks = rng.random((TILE, TILE)) < 0.05
    img[cracks] *= 0.75
    return img


def _brick(rng: np.random.Generator) -> NDArray[np.float64]:
    img = _noisy(rng, (138, 134, 128), 0.07)
    for y in range(TILE):
        row = y // 4
        offset = 4 if row % 2 else 0
        for x in range(TILE):
            if y % 4 == 3 or (x + offset) % 8 == 7:
                img[y, x] = (78, 74, 72)  # mortar
    return img
