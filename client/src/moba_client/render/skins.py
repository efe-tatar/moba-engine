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
    "stripes",
    "hair",
    "leather",
    "trim",
    "hat",
    "face_witch",
    "corset",
    "scales",
    "belly",
    "membrane",
    "horn",
    "face_drake",
    "snout",
    "burlap",
    "bullseye",
    "face_dummy",
    "face_fish",
    "iron",
    "plate",
    "visor",
    "shield",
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
        "stripes": _stripes,
        "hair": _hair,
        "leather": _leather,
        "trim": _trim,
        "hat": _hat,
        "face_witch": _face_witch,
        "corset": _corset,
        "scales": _scales,
        "belly": _belly,
        "membrane": _membrane,
        "horn": _horn,
        "face_drake": _face_drake,
        "snout": _snout,
        "burlap": _burlap,
        "bullseye": _bullseye,
        "face_dummy": _face_dummy,
        "face_fish": _face_fish,
        "iron": _iron,
        "plate": _plate,
        "visor": _visor,
        "shield": _shield,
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


def _scales(rng: np.random.Generator) -> Image:
    """Fish scales: rows of round-bottomed scales, each row overlapping the one above and
    shifted by half a scale. Each scale is lit at its root and darkens to its rim."""
    width, height = 8, 4  # two scales across a tile, four rows down it
    shade = np.ones((TILE, TILE))
    y, x = np.mgrid[0:TILE, 0:TILE]
    for row in range(-1, TILE // height + 1):  # top to bottom: each row covers the last
        for column in range(-1, TILE // width + 1):
            cx = column * width + (width / 2) * (row % 2) + width / 2
            cy = row * height
            dx = (x - cx + TILE / 2) % TILE - TILE / 2  # wrap, so the tile repeats
            dy = (y - cy + TILE / 2) % TILE - TILE / 2
            r = np.hypot(dx / (width / 2 + 0.4), dy / (height + 0.6))
            inside = (r < 1.0) & (dy >= 0)
            shade[inside] = 1.04 - 0.16 * r[inside] ** 2
            shade[inside & (r > 0.8)] = 0.8  # the rim
    return _tint(shade * _noise(rng, 0.025))


def _belly(rng: np.random.Generator) -> Image:
    """Belly plates: wide bands with a dark seam between them."""
    shade = _noise(rng, 0.03)
    shade[3::4, :] *= 0.72
    shade[0::4, :] *= 1.05
    return _tint(shade)


def _membrane(rng: np.random.Generator) -> Image:
    """A thin wing: light, with dark veins fanning out."""
    shade = _noise(rng, 0.03) * 0.96
    for y in range(TILE):
        for vein in (1, 6, 11):
            shade[y, (vein + y // 3) % TILE] *= 0.7
    return _tint(shade)


def _horn(rng: np.random.Generator) -> Image:
    """Horn and spikes: ridged bands, rougher than bone."""
    shade = _noise(rng, 0.05)
    shade[::3, :] *= 0.8
    return _tint(shade)


def _face_drake(rng: np.random.Generator) -> Image:
    """The top of a drake's face (its snout covers the rest): heavy brows over big green
    eyes, a white catch of light in each."""
    shade = _noise(rng, 0.02)
    shade[2, :] *= 0.9
    img = _tint(shade)
    brows = np.zeros((TILE, TILE), bool)
    brows[3, 2:7] = brows[3, 9:14] = True
    brows[2, 2] = brows[2, 13] = True  # raised at the outer ends: bold, not angry
    img[brows, :3] = (150, 150, 150)
    whites = np.zeros((TILE, TILE), bool)
    whites[4:9, 3:7] = whites[4:9, 9:13] = True
    _paint(img, whites, (250, 244, 228))
    irises = np.zeros((TILE, TILE), bool)
    irises[5:9, 4:6] = irises[5:9, 10:12] = True
    _paint(img, irises, (64, 186, 96))
    _paint(img, _pixels((6, 5), (7, 5), (8, 5), (6, 10), (7, 10), (8, 10)), (20, 40, 26))
    _paint(img, _pixels((5, 4), (5, 11)), (255, 255, 255))
    _paint(img, _pixels(*((4, x) for x in (3, 4, 5, 6, 9, 10, 11, 12))), (66, 18, 20))  # lids
    return img


def _snout(rng: np.random.Generator) -> Image:
    """A drake's snout front: two nostrils and a wide grin with one little fang."""
    shade = _noise(rng, 0.02) * 1.02
    img = _tint(shade)
    _paint(img, _pixels((4, 4), (5, 4), (4, 11), (5, 11)), (70, 14, 16))  # nostrils
    mouth = np.zeros((TILE, TILE), bool)
    mouth[11, 3:13] = True
    mouth[10, 2] = mouth[10, 13] = True  # turned up at the corners
    _paint(img, mouth, (70, 14, 16))
    _paint(img, _pixels((12, 5), (13, 5)), (250, 240, 220))  # a fang
    return img


def _burlap(rng: np.random.Generator) -> Image:
    """Coarse sackcloth: a loose weave of light and dark threads."""
    shade = _noise(rng, 0.06) * 0.92
    y, x = np.mgrid[0:TILE, 0:TILE]
    shade[(x + y) % 2 == 0] *= 0.95
    shade[:, 5] *= 0.85  # a seam
    return _tint(shade)


def _bullseye(rng: np.random.Generator) -> Image:
    """A target painted on sackcloth: red and cream rings."""
    img = _burlap(rng)
    y, x = np.mgrid[0:TILE, 0:TILE]
    ring = np.hypot(x - 7.5, y - 7.5)
    _paint(img, ring < 6.5, (196, 48, 40))
    _paint(img, ring < 4.8, (238, 224, 196))
    _paint(img, ring < 3.0, (196, 48, 40))
    _paint(img, ring < 1.3, (238, 224, 196))
    return img


def _face_dummy(rng: np.random.Generator) -> Image:
    """A sack head: two button eyes and a stitched grin."""
    img = _burlap(rng)
    buttons = np.zeros((TILE, TILE), bool)
    buttons[5:8, 3:6] = buttons[5:8, 10:13] = True
    _paint(img, buttons, (52, 40, 34))
    _paint(img, _pixels((5, 3), (5, 10)), (120, 104, 92))  # the buttons' shine
    stitches = _pixels(*((11, col) for col in range(4, 12)), (10, 3), (10, 12))
    _paint(img, stitches, (70, 50, 40))
    crossing = ((row, col) for row in (10, 12) for col in (5, 7, 9))  # across the seam
    _paint(img, _pixels(*crossing), (70, 50, 40))
    return img


def _face_fish(rng: np.random.Generator) -> Image:
    """A big fish's brow (its jaw is a part of its own): round yellow eyes far apart under a
    heavy scowl."""
    img = _tint(_noise(rng, 0.03))
    brows = np.zeros((TILE, TILE), bool)
    for column, row in ((1, 3), (2, 3), (3, 4), (4, 4), (5, 5)):  # sloping down to the middle
        brows[row, column] = brows[row, TILE - 1 - column] = True
    img[brows, :3] = (90, 90, 90)
    eyes = np.zeros((TILE, TILE), bool)
    eyes[5:10, 1:5] = eyes[5:10, 11:15] = True
    eyes[5, 4] = eyes[5, 11] = False  # cut by the scowl
    _paint(img, eyes, (246, 214, 92))
    pupils = np.zeros((TILE, TILE), bool)
    pupils[6:9, 3] = pupils[6:9, 12] = True
    _paint(img, pupils, (24, 20, 16))
    _paint(img, _pixels((6, 2), (6, 13)), (255, 250, 220))
    img[13:16, :, :3] = (img[13:16, :, :3] * 0.8).astype(np.uint8)  # the upper lip's shadow
    return img


def _iron(rng: np.random.Generator) -> Image:
    """Old ship's iron: dark and pitted, with patches of rust."""
    shade = _noise(rng, 0.1) * 0.9
    img = _tint(shade)
    rust = rng.random((TILE, TILE)) < 0.07
    img[rust, :3] = (255, 170, 120)  # tints the iron towards rust
    return img


def _plate(rng: np.random.Generator) -> Image:
    """Plate armour: smooth and bright, a lit top edge, a dark seam and a few rivets."""
    shade = _noise(rng, 0.025)
    shade[0, :] *= 1.15
    shade[-1, :] *= 0.75
    shade[7, :] *= 0.85  # where two plates overlap
    for x in (3, 12):
        shade[3, x] *= 1.3  # rivets
        shade[11, x] *= 1.3
    return _tint(np.clip(shade, 0, 1.2) / 1.2 * 1.1)


def _visor(rng: np.random.Generator) -> Image:
    """A helmet's front: a dark eye slit, a ridge down the middle, breathing holes."""
    img = _plate(rng)
    slit = np.zeros((TILE, TILE), bool)
    slit[6:8, 2:14] = True
    _paint(img, slit, (24, 24, 32))
    img[2:15, 7:9, :3] = (img[2:15, 7:9, :3] * 1.1).clip(0, 255).astype(np.uint8)  # the ridge
    holes = _pixels(*((row, col) for row in (10, 12) for col in (4, 6, 9, 11)))
    _paint(img, holes, (30, 30, 38))
    return img


def _shield(rng: np.random.Generator) -> Image:
    """A shield front in the team colour: a steel rim and a pale cross."""
    img = _tint(_noise(rng, 0.03))
    rim = np.zeros((TILE, TILE), bool)
    rim[[0, 1, -2, -1], :] = True
    rim[:, [0, 1, -2, -1]] = True
    _paint(img, rim, (176, 180, 192))
    cross = np.zeros((TILE, TILE), bool)
    cross[3:13, 7:9] = True
    cross[6:8, 4:12] = True
    _paint(img, cross, (236, 226, 196))
    return img
