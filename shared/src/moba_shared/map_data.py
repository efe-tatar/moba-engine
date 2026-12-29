"""Maps: loaded from TOML files in data/maps/.

Format:

    name = "Test Arena"
    modes = ["arena"]
    layout = '''
    #####
    #...#
    #####
    '''

    [[spawns]]
    x = 1.5
    y = 1.5
    team = 0      # optional: team slot index; leave out for a spawn any team can use

Layout characters: `.` floor, `#` wall, `~` void. Row 0 is y = 0.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from moba_shared.geometry import Vec2
from moba_shared.grid import Cell, Grid

LAYOUT_CHARS = {".": Cell.FLOOR, "#": Cell.WALL, "~": Cell.VOID}

SPAWN_CLEARANCE = 0.45
"""A spawn point must leave this much room around it."""


_MAP_ID = re.compile(r"[a-z0-9_]{1,64}")


class MapError(ValueError):
    pass


def map_file(data_dir: Path, map_id: str) -> Path:
    """Path of a map from its id (the file name without .toml)."""
    if not _MAP_ID.fullmatch(map_id):  # never let a server send us "../../something"
        raise MapError(f"invalid map id {map_id!r}")
    return data_dir / "maps" / f"{map_id}.toml"


@dataclass(frozen=True, slots=True)
class SpawnPoint:
    pos: Vec2
    team: int | None


@dataclass(frozen=True, slots=True)
class MapData:
    name: str
    modes: tuple[str, ...]
    grid: Grid
    spawns: tuple[SpawnPoint, ...]
    content_hash: str
    """Identifies the exact map contents; server and client must have the same."""


def load_map(path: Path) -> MapData:
    try:
        return parse_map(path.read_text(encoding="utf-8"))
    except MapError as e:
        raise MapError(f"{path}: {e}") from e


def parse_map(text: str) -> MapData:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise MapError(f"invalid TOML: {e}") from e

    name = doc.get("name")
    if not isinstance(name, str):
        raise MapError("'name' must be a string")
    modes = _list_of(doc, "modes", str)
    grid = _parse_layout(doc.get("layout"))
    spawns = tuple(_parse_spawn(s, grid) for s in _tables(doc, "spawns"))
    normalized = text.replace("\r\n", "\n").encode()  # same hash whatever the line endings
    content_hash = hashlib.sha256(normalized).hexdigest()[:16]
    return MapData(name, tuple(modes), grid, spawns, content_hash)


def _parse_layout(layout: object) -> Grid:
    if not isinstance(layout, str):
        raise MapError("'layout' must be a string")
    rows = [row.strip() for row in layout.strip().splitlines()]
    if not rows or not rows[0]:
        raise MapError("layout is empty")
    width = len(rows[0])
    cells = bytearray()
    for y, row in enumerate(rows):
        if len(row) != width:
            raise MapError(f"layout row {y} has {len(row)} cells, expected {width}")
        for x, ch in enumerate(row):
            if ch not in LAYOUT_CHARS:
                raise MapError(f"unknown layout character {ch!r} at ({x}, {y})")
            cells.append(LAYOUT_CHARS[ch])
    return Grid(width, len(rows), bytes(cells))


def _parse_spawn(table: dict[str, Any], grid: Grid) -> SpawnPoint:
    x, y, team = table.get("x"), table.get("y"), table.get("team")
    if not isinstance(x, int | float) or not isinstance(y, int | float):
        raise MapError("each spawn needs numeric 'x' and 'y'")
    if team is not None and not isinstance(team, int):
        raise MapError("spawn 'team' must be an integer")
    pos = Vec2(float(x), float(y))
    if not grid.circle_clear(pos, SPAWN_CLEARANCE):
        raise MapError(f"spawn at ({pos.x}, {pos.y}) is not on open floor")
    return SpawnPoint(pos, team)


def _list_of[T](doc: dict[str, Any], key: str, kind: type[T]) -> list[T]:
    value: object = doc.get(key, [])
    if not isinstance(value, list):
        raise MapError(f"{key!r} must be a list")
    items: list[object] = value  # pyright: ignore[reportUnknownVariableType]
    if not all(isinstance(item, kind) for item in items):
        raise MapError(f"every entry of {key!r} must be a {kind.__name__}")
    return items  # pyright: ignore[reportReturnType]


def _tables(doc: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """An array of TOML tables (`[[key]]`); TOML keys are always strings."""
    return _list_of(doc, key, dict)  # pyright: ignore[reportUnknownVariableType]
