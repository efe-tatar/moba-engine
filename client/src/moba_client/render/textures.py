"""Procedural 16x16 pixel-art block textures, packed in one atlas.

Generated in code (seeded, so always identical): no image files to ship or license.
"""

from enum import IntEnum

import numpy as np
from numpy.typing import NDArray

TILE = 16
ATLAS_TILES = 16
FLOOR_CONTRAST = 0.55
"""Floors keep this much of their pixel-to-pixel contrast: the ground stays quiet so units
stand out (the first rule of a readable battlefield)."""
FLOOR_BRIGHTNESS = 0.88
FLOOR_SATURATION = 0.85
"""Tiles per atlas row; the atlas is ATLAS_TILES * TILE pixels wide and TILE high."""

type Image = NDArray[np.uint8]
type Pixels = NDArray[np.float64]


class Tile(IntEnum):
    GRASS_TOP = 0
    GRASS_SIDE = 1
    DIRT = 2
    STONE = 3
    BRICK = 4
    PLANKS = 5
    DARK_PLANKS = 6
    COBBLE = 7
    CRATE = 8
    LOG_SIDE = 9
    LOG_TOP = 10
    DECK = 11
    BEAMS = 12
    """Rough dark timber under plank floors."""


def build_atlas() -> Image:
    """RGBA atlas, row 0 = top of the image."""
    rng = np.random.default_rng(1234)
    tiles = {
        Tile.GRASS_TOP: _floor(_grass_top(rng)),
        Tile.GRASS_SIDE: _grass_side(rng),
        Tile.DIRT: _dirt(rng),
        Tile.STONE: _edged(_stone(rng), 0.88),
        Tile.BRICK: _brick(rng),
        Tile.PLANKS: _floor(_planks(rng, (176, 132, 84))),
        Tile.DARK_PLANKS: _planks(rng, (98, 68, 46)),
        Tile.COBBLE: _floor(_cobble(rng)),
        Tile.CRATE: _crate(rng),
        Tile.LOG_SIDE: _log_side(rng),
        Tile.LOG_TOP: _log_top(rng),
        Tile.DECK: _floor(_planks(rng, (150, 108, 70), vertical=True)),
        Tile.BEAMS: _edged(_planks(rng, (78, 56, 40)), 0.8),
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


def _noisy(rng: np.random.Generator, base: tuple[int, int, int], spread: float) -> Pixels:
    shade = rng.uniform(-spread, spread, (TILE, TILE, 1))
    return np.array(base, dtype=np.float64) * (1.0 + shade)


def _floor(img: Pixels) -> Pixels:
    """Calm a walkable texture: less contrast, a little darker and less saturated."""
    mean = img.reshape(-1, 3).mean(axis=0)
    out = mean + (img - mean) * FLOOR_CONTRAST
    grey = out.mean(axis=2, keepdims=True)
    out = grey + (out - grey) * FLOOR_SATURATION
    return out * FLOOR_BRIGHTNESS


def _edged(img: Pixels, factor: float) -> Pixels:
    """Darken the outer ring of pixels: gives blocks the chunky outlined look."""
    out = img.copy()
    out[0, :] *= factor
    out[-1, :] *= factor
    out[:, 0] *= factor
    out[:, -1] *= factor
    return out


def _grass_top(rng: np.random.Generator) -> Pixels:
    img = _noisy(rng, (86, 118, 60), 0.10)
    specks = rng.random((TILE, TILE)) < 0.07
    img[specks] *= 1.15
    return img


def _dirt(rng: np.random.Generator) -> Pixels:
    img = _noisy(rng, (128, 92, 62), 0.14)
    pebbles = rng.random((TILE, TILE)) < 0.06
    img[pebbles] = img[pebbles] * 0.7
    return img


def _grass_side(rng: np.random.Generator) -> Pixels:
    img = _dirt(rng)
    grass = _grass_top(rng)
    for x in range(TILE):
        depth = 3 + int(rng.integers(0, 3))  # jagged fringe hanging over the dirt
        img[:depth, x] = grass[:depth, x]
    return img


def _stone(rng: np.random.Generator) -> Pixels:
    img = _noisy(rng, (122, 122, 126), 0.10)
    cracks = rng.random((TILE, TILE)) < 0.05
    img[cracks] *= 0.75
    return img


def _brick(rng: np.random.Generator) -> Pixels:
    """Large pale stone blocks with dark joints."""
    img = _noisy(rng, (150, 144, 134), 0.06)
    for y in range(TILE):
        row = y // 8
        offset = 6 if row % 2 else 0
        for x in range(TILE):
            if y % 8 == 7 or (x + offset) % 12 == 11:
                img[y, x] = (82, 78, 76)  # mortar
            elif y % 8 == 0 or (x + offset) % 12 == 0:
                img[y, x] *= 1.08  # a lit upper-left edge on each block
    return img


def _planks(rng: np.random.Generator, base: tuple[int, int, int], vertical: bool = False) -> Pixels:
    """Boards 4 pixels wide with dark gaps, staggered ends and grain streaks."""
    img = np.zeros((TILE, TILE, 3))
    for board in range(4):
        tone = np.array(base, dtype=np.float64) * rng.uniform(0.9, 1.08)
        rows = slice(board * 4, board * 4 + 4)
        grain = rng.uniform(-0.07, 0.07, (4, TILE, 1))
        grain = np.repeat(grain[:, ::4], 4, axis=1)  # streaks along the board
        img[rows] = tone * (1.0 + grain + rng.uniform(-0.03, 0.03, (4, TILE, 1)))
        img[board * 4 + 3] *= 0.62  # gap between boards
        img[board * 4] *= 1.07
        seam = int(rng.integers(2, 14))
        img[rows, seam] *= 0.7  # board end
    return img.transpose(1, 0, 2).copy() if vertical else img


def _cobble(rng: np.random.Generator) -> Pixels:
    """Rounded stones of varied grey, packed with dark gaps (a tiling Voronoi pattern)."""
    points = rng.uniform(0, TILE, (6, 2))
    tones = rng.uniform(0.9, 1.08, 6)
    img = np.zeros((TILE, TILE, 3))
    for y in range(TILE):
        for x in range(TILE):
            d: list[float] = []
            for px, py in points:
                dx = min(abs(x + 0.5 - px), TILE - abs(x + 0.5 - px))
                dy = min(abs(y + 0.5 - py), TILE - abs(y + 0.5 - py))
                d.append(float(dx * dx + dy * dy))
            order = sorted(range(len(d)), key=d.__getitem__)
            nearest, second = d[order[0]] ** 0.5, d[order[1]] ** 0.5
            base = np.array((132, 129, 124)) * tones[order[0]]
            if second - nearest < 0.9:
                base = np.array((86, 83, 80))  # gap between stones
            else:
                base = base * (1.06 - 0.025 * nearest)  # rounded: lighter in the middle
            img[y, x] = base * rng.uniform(0.97, 1.03)
    return img


def _crate(rng: np.random.Generator) -> Pixels:
    img = _planks(rng, (170, 124, 74), vertical=True)
    frame = np.array((96, 66, 42), dtype=np.float64)
    for i in range(TILE):
        for j in (0, 1, TILE - 2, TILE - 1):
            img[i, j] = img[j, i] = frame * rng.uniform(0.9, 1.1)
        if 2 <= i < TILE - 2:  # diagonal brace
            img[i, i] = img[i, min(TILE - 3, i + 1)] = frame * 1.1
    return img


def _log_side(rng: np.random.Generator) -> Pixels:
    img = _noisy(rng, (104, 76, 50), 0.08)
    for x in range(TILE):
        img[:, x] *= rng.uniform(0.8, 1.1)  # bark ridges run along the log
    return _edged(img, 0.85)


def _log_top(rng: np.random.Generator) -> Pixels:
    img = np.zeros((TILE, TILE, 3))
    for y in range(TILE):
        for x in range(TILE):
            r = ((x - 7.5) ** 2 + (y - 7.5) ** 2) ** 0.5
            ring = 0.9 + 0.12 * (int(r) % 3 == 0)
            img[y, x] = np.array((176, 138, 92)) * ring * rng.uniform(0.95, 1.05)
            if r > 6.8:
                img[y, x] = np.array((96, 70, 46)) * rng.uniform(0.9, 1.1)  # bark
    return img
