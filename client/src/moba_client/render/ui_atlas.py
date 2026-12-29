"""One texture for the whole UI: a white pixel (plain rectangles), font glyphs and icons.

Built with numpy at startup, so it can be tested without a GPU. Coordinates returned by
`uv` are (u0, v0, u1, v1) with v = 0 at the image's first row, the way it is uploaded.
"""

import numpy as np
from numpy.typing import NDArray

from moba_client.render import font

type Image = NDArray[np.uint8]
"""RGBA, row 0 at the top."""
type UV = tuple[float, float, float, float]

ATLAS_SIZE = 512
PADDING = 1
WHITE = "white"


class UiAtlas:
    def __init__(self, icons: dict[str, Image]) -> None:
        images: dict[str, Image] = {WHITE: np.full((2, 2, 4), 255, dtype=np.uint8)}
        for ch, bitmap in font.GLYPHS.items():
            img = np.zeros((*bitmap.shape, 4), dtype=np.uint8)
            img[bitmap] = 255  # white, coloured per quad
            images[_glyph_key(ch)] = img
        for name, icon in icons.items():
            images[_icon_key(name)] = icon
        self.icons = frozenset(icons)
        self.image = np.zeros((ATLAS_SIZE, ATLAS_SIZE, 4), dtype=np.uint8)
        self._uvs: dict[str, UV] = {}
        self._pack(images)

    def uv(self, key: str) -> UV:
        return self._uvs[key]

    @property
    def white(self) -> UV:
        u0, v0, u1, v1 = self._uvs[WHITE]  # the middle of the white block: no edge bleeding
        return ((u0 + u1) / 2, (v0 + v1) / 2, (u0 + u1) / 2, (v0 + v1) / 2)

    def glyph(self, ch: str) -> UV:
        return self._uvs.get(_glyph_key(ch)) or self._uvs[_glyph_key(font.FALLBACK)]

    def icon(self, name: str) -> UV | None:
        return self._uvs.get(_icon_key(name))

    def _pack(self, images: dict[str, Image]) -> None:
        """Shelf packing: tallest first, left to right, row by row."""
        x = y = shelf = 0
        for key, img in sorted(images.items(), key=lambda kv: (-kv[1].shape[0], kv[0])):
            h, w = img.shape[:2]
            if x + w + PADDING > ATLAS_SIZE:
                x, y, shelf = 0, y + shelf + PADDING, 0
            if y + h > ATLAS_SIZE:
                raise ValueError("UI atlas is full")
            self.image[y : y + h, x : x + w] = img
            self._uvs[key] = (
                x / ATLAS_SIZE,
                y / ATLAS_SIZE,
                (x + w) / ATLAS_SIZE,
                (y + h) / ATLAS_SIZE,
            )
            x += w + PADDING
            shelf = max(shelf, h)


def _glyph_key(ch: str) -> str:
    return f"glyph:{ch}"


def _icon_key(name: str) -> str:
    return f"icon:{name}"
