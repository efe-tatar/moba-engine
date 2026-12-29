"""Ability icons: 16x16 pixel art in data/icons/<ability id>.toml.

    pixels = '''
    ....ab..
    ...
    '''
    [palette]
    a = "#ffd040"

One character per pixel; `.` is transparent. Only the client reads these files.
"""

import re
import tomllib
from pathlib import Path

import numpy as np

from moba_client.render.ui_atlas import Image
from moba_shared.data_reader import DataError, Table

ICON_SIZE = 16
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def load_icons(data_dir: Path) -> dict[str, Image]:
    icons: dict[str, Image] = {}
    for path in sorted((data_dir / "icons").glob("*.toml")):
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise DataError(f"{path}: invalid TOML: {e}") from e
        icons[path.stem] = parse_icon(Table(raw, f"icons/{path.name}"))
    return icons


def parse_icon(t: Table) -> Image:
    rows = [r.strip() for r in t.string("pixels").strip().splitlines()]
    palette_table = t.table("palette")
    if palette_table is None:
        raise t.error("missing [palette]")
    palette: dict[str, tuple[int, int, int]] = {}
    for key in list(palette_table.raw):
        color = palette_table.string(key)
        if len(key) != 1 or not _COLOR.fullmatch(color):
            raise palette_table.error(f'palette entries look like a = "#ffd040" (got {key!r})')
        palette[key] = (int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))
    palette_table.done()
    t.done()
    if len(rows) != ICON_SIZE or any(len(r) != ICON_SIZE for r in rows):
        raise t.error(f"'pixels' must be {ICON_SIZE}x{ICON_SIZE}")
    img = np.zeros((ICON_SIZE, ICON_SIZE, 4), dtype=np.uint8)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == ".":
                continue
            if ch not in palette:
                raise t.error(f"pixel {ch!r} at ({x}, {y}) is not in the palette")
            img[y, x] = (*palette[ch], 255)
    return img
