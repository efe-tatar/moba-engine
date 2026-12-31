"""Pixel-art skins for model parts: 16x16 tiles, generated in code like the block textures.

A part can have a `texture`, tiled over every face at the same pixel size whatever the
part's size (TEXELS_PER_UNIT), and a `front`, stretched once over its +x face (a face, a
corset's lacing). Each pixel either tints (alpha TINT: the part's colour times the pixel's
rgb, so one cloth pattern works in any colour) or is painted (alpha PAINT: the pixel's own
colour, for eyes, lips, gold thread).
"""

import numpy as np
from numpy.typing import NDArray

TILE = 16
TEXELS_PER_UNIT = 40.0
"""Pixels per world unit on tiled faces: a head (0.32 across) is about 13 pixels wide."""
TINT = 128
PAINT = 255

type Image = NDArray[np.uint8]
type Shade = NDArray[np.float64]

SKIN_NAMES = (
    "cloth",
    "velvet",
    "stripes",
    "hair",
    "leather",
    "trim",
    "hat",
    "face_witch",
    "corset",
)
SKIN_TILES = {name: i for i, name in enumerate(SKIN_NAMES)}
"""Skin name -> tile index in the atlas (what the shader is given)."""


def tile_index(name: str) -> float:
    """The atlas tile of a skin, or -1 for none (a plain colour)."""
    return float(SKIN_TILES[name]) if name else -1.0


def build_skins() -> Image:
    """RGBA atlas, one row of tiles; row 0 is the top of each tile."""
    rng = np.random.default_rng(77)
    makers = {
        "cloth": _cloth,
        "velvet": _velvet,
        "stripes": _stripes,
        "hair": _hair,
        "leather": _leather,
        "trim": _trim,
        "hat": _hat,
        "face_witch": _face_witch,
        "corset": _corset,
    }
    atlas = np.zeros((TILE, TILE * len(SKIN_NAMES), 4), np.uint8)
    for name, make in makers.items():
        i = SKIN_TILES[name]
        atlas[:, i * TILE : (i + 1) * TILE] = make(rng)
    return atlas


def _tint(shade: Shade) -> Image:
    """A tile that multiplies the part's colour by these grey (or coloured) shades."""
    if shade.ndim == 2:
        shade = np.repeat(shade[:, :, None], 3, axis=2)
    out = np.zeros((TILE, TILE, 4), np.uint8)
    out[:, :, :3] = np.clip(shade * 255, 0, 255).astype(np.uint8)
    out[:, :, 3] = TINT
    return out


def _paint(img: Image, mask: NDArray[np.bool_], rgb: tuple[int, int, int]) -> None:
    img[mask, :3] = rgb
    img[mask, 3] = PAINT


def _noise(rng: np.random.Generator, spread: float) -> Shade:
    return 1.0 + rng.uniform(-spread, spread, (TILE, TILE))


def _cloth(rng: np.random.Generator) -> Image:
    """Woven cloth: soft noise and vertical folds."""
    shade = _noise(rng, 0.05) * 0.92
    for x in (2, 7, 12):
        shade[:, x] *= 0.82  # the fold's shadow
        shade[:, (x + 1) % TILE] *= 1.06  # and its lit edge
    shade[rng.random((TILE, TILE)) < 0.04] *= 0.88
    return _tint(shade)


def _velvet(rng: np.random.Generator) -> Image:
    """Heavy, deep cloth (a cape): darker, with long soft folds."""
    shade = _noise(rng, 0.04) * 0.86
    x = np.arange(TILE)
    shade *= 0.92 + 0.08 * np.sin(x / TILE * np.pi * 4)[None, :]
    shade[:, 5] *= 0.8
    shade[:, 11] *= 0.8
    return _tint(shade)


def _stripes(rng: np.random.Generator) -> Image:
    """Striped stockings: the part's colour and a dark band, two pixels each."""
    shade = _noise(rng, 0.03)
    y = np.arange(TILE)
    shade[(y // 2) % 2 == 1, :] *= 0.32
    return _tint(shade)


def _hair(rng: np.random.Generator) -> Image:
    """Long hair: strands of slightly different shades, a few highlights."""
    strands = rng.uniform(0.7, 1.0, TILE)
    shade = np.repeat(strands[None, :], TILE, axis=0) * _noise(rng, 0.04)
    for x in rng.choice(TILE, 3, replace=False):
        shade[rng.integers(0, 6) : rng.integers(8, 16), x] = 1.25  # a lighter strand
    shade[:, ::5] *= 0.75
    return _tint(np.clip(shade, 0, 1.3) / 1.3)


def _leather(rng: np.random.Generator) -> Image:
    """Leather: mottled, with a stitched seam."""
    shade = _noise(rng, 0.08) * 0.9
    shade[0, :] *= 0.7
    shade[-1, :] *= 0.7
    shade[2, ::3] *= 1.25  # stitches
    shade[-3, 1::3] *= 1.25
    return _tint(shade)


def _trim(rng: np.random.Generator) -> Image:
    """Embroidered band: bright with dark edge lines and a stitched pattern."""
    shade = _noise(rng, 0.03)
    shade[:2, :] *= 0.55
    shade[-2:, :] *= 0.55
    x = np.arange(TILE)
    shade[7:9, (x % 4) < 2] *= 0.8
    return _tint(shade)


def _hat(rng: np.random.Generator) -> Image:
    """A worn felt hat: dark, patched, with a few stitches."""
    shade = _noise(rng, 0.06) * 0.9
    shade[9:14, 3:8] *= 0.78  # a patch
    shade[9, 3:8] *= 1.3
    shade[13, 3:8] *= 1.3
    shade[4, 10:15:2] *= 1.35  # stitches
    return _tint(shade)


HAIR_RGB = (204, 166, 92)
"""Painted hair (the fringe on the face): the hair parts' colour (blonde) times the average
shade of the hair texture, so the two match."""


def _face_witch(_rng: np.random.Generator) -> Image:
    """A witch's face, made for a 16x16 head front: a swept blonde fringe, thin arched
    brows, violet eyes with a dark lash line, a little blush and a small rose mouth."""
    shade = np.ones((TILE, TILE))
    shade[15, :] *= 0.94  # under the chin
    shade[10, 7:9] *= 0.93  # the nose's shadow
    img = _tint(shade)
    blush = np.zeros((TILE, TILE), bool)
    blush[11, 3:5] = True
    blush[11, 11:13] = True
    img[blush, :3] = (255, 226, 228)  # tints the skin a soft pink
    fringe = np.zeros((TILE, TILE), bool)
    fringe[:4, :] = True  # a straight fringe, longer at the sides
    fringe[4, [0, 1, 2, 13, 14, 15]] = True
    fringe[5, [0, 1, 14, 15]] = True
    fringe[6:12, [0, 15]] = True  # down the sides of the face
    _paint(img, fringe, HAIR_RGB)
    strands = fringe & (np.arange(TILE)[None, :] % 3 == 1) & (np.arange(TILE)[:, None] < 4)
    _paint(img, strands, (182, 142, 72))
    _paint(img, _pixels((6, 4), (6, 5), (5, 6), (6, 10), (6, 11), (5, 9)), (156, 112, 62))  # brows
    lashes = np.zeros((TILE, TILE), bool)
    lashes[7, 4:7] = True
    lashes[7, 9:12] = True
    _paint(img, lashes, (60, 32, 54))
    _paint(img, _pixels((8, 4), (9, 4), (8, 11), (9, 11)), (244, 240, 236))  # whites
    irises = np.zeros((TILE, TILE), bool)
    irises[8:10, 5:7] = True
    irises[8:10, 9:11] = True
    _paint(img, irises, (132, 68, 196))
    _paint(img, _pixels((8, 6), (8, 9)), (222, 196, 250))  # a catch of light in each eye
    _paint(img, _pixels((9, 5), (9, 10)), (84, 38, 128))
    _paint(img, _pixels((12, 7), (12, 8)), (196, 92, 118))  # a small closed mouth
    return img


def _pixels(*cells: tuple[int, int]) -> NDArray[np.bool_]:
    """A mask of single pixels, each given as (row, column)."""
    mask = np.zeros((TILE, TILE), bool)
    for row, column in cells:
        mask[row, column] = True
    return mask


def _corset(rng: np.random.Generator) -> Image:
    """A bodice front: dark cloth, crossed gold lacing down the middle, a pale shirt edge."""
    img = _cloth(rng)
    lace = np.zeros((TILE, TILE), bool)
    for y in range(2, TILE - 1):
        offset = (y % 4) - 1.5  # the laces zigzag across the opening
        lace[y, int(7.5 + offset)] = True
        lace[y, int(7.5 - offset)] = True
    _paint(img, lace, (226, 182, 88))
    collar = np.zeros((TILE, TILE), bool)
    collar[0:2, 4:12] = True
    _paint(img, collar, (204, 190, 210))
    return img
