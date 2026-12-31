"""Maps: loaded from TOML files in data/maps/.

Format:

    name = "Test Arena"
    modes = ["arena"]
    teams = 2           # optional: players are split into this many teams (0 = free-for-all)
    void = "water"      # optional, visual only: what `~` cells look like ("sky" by default)
    layout = '''
    #####
    #...#
    #####
    '''

    [[spawns]]
    x = 1.5
    y = 1.5
    team = 0      # optional: team slot index; leave out for a spawn any team can use

    [[structures]]
    kind = "turret"     # id of a file in data/structures
    team = 0
    x = 4.0
    y = 2.0

    [[dummies]]
    kind = "dummy"      # id of a file in data/dummies: a training dummy, on open floor
    team = 1
    x = 1.5
    y = 1.5

    [[lanes]]           # two-team maps: a path minions follow, from team 0's end to team 1's
    points = [[1.5, 1.5], [3.5, 1.5]]

    [minions]           # waves of minions down every lane, from both ends
    kind = "knight"     # id of a file in data/minions
    first_wave = 10.0   # seconds into the game
    every = 25.0        # seconds between waves
    per_wave = 6

    [[powerups]]        # any map: a power-up lies here, and comes back after it is taken
    kind = "haste"      # id of a file in data/powerups
    x = 2.5
    y = 0.5

Layout characters: `.` floor, `#` wall, `~` void, `o` obstacle. Row 0 is y = 0. Nobody can
walk on the void; projectiles fly over it, and pulls drag units across it when they land on
floor. Whether it is a sky abyss or the sea changes only how it looks.

Optional visual layers, the same size as the layout. Only the client draws them; game logic
never looks at them (height is visual only):

    heights    one digit per cell: the level of its surface in blocks (`.` = 0)
    materials  one character per cell, what the block is made of (`.` = the default)
    decor      one character per cell, a prop drawn there (`.` = nothing)

The client decides what each material and decor character looks like.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from moba_shared.geometry import Vec2
from moba_shared.grid import Cell, Grid

LAYOUT_CHARS = {".": Cell.FLOOR, "#": Cell.WALL, "~": Cell.VOID, "o": Cell.OBSTACLE}
EMPTY = "."
"""In the visual layers: the default material, no decor, or height 0."""

VOIDS = ("sky", "water")
"""What the void can look like (the first is the default)."""
SPAWN_CLEARANCE = 0.45
"""A spawn point must leave this much room around it."""
MAX_TEAMS = 8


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
class Placement:
    """A structure or a training dummy, put on the map for a team."""

    kind: str
    """Its id in the game data (data/structures or data/dummies)."""
    team: int
    pos: Vec2


@dataclass(frozen=True, slots=True)
class MinionWaves:
    kind: str
    """Id of a minion in the game data (data/minions)."""
    first: float
    every: float
    size: int


@dataclass(frozen=True, slots=True)
class MapLook:
    """Visual layers, one character per cell (row-major, like the grid)."""

    width: int
    height: int
    heights: bytes
    materials: str
    decor: str
    void: str = VOIDS[0]

    def level(self, cx: int, cy: int) -> int:
        """Surface level of a cell, in blocks (0 outside the map)."""
        if 0 <= cx < self.width and 0 <= cy < self.height:
            return self.heights[cy * self.width + cx]
        return 0

    def material(self, cx: int, cy: int) -> str:
        if 0 <= cx < self.width and 0 <= cy < self.height:
            return self.materials[cy * self.width + cx]
        return EMPTY

    def prop(self, cx: int, cy: int) -> str:
        if 0 <= cx < self.width and 0 <= cy < self.height:
            return self.decor[cy * self.width + cx]
        return EMPTY


@dataclass(frozen=True, slots=True)
class MapData:
    name: str
    modes: tuple[str, ...]
    grid: Grid
    spawns: tuple[SpawnPoint, ...]
    content_hash: str
    """Identifies the exact map contents; server and client must have the same."""
    teams: int = 0
    """Number of teams players are split into; 0 = free-for-all."""
    structures: tuple[Placement, ...] = ()
    dummies: tuple[Placement, ...] = ()
    look: MapLook = field(default_factory=lambda: MapLook(0, 0, b"", "", ""))
    lanes: tuple[tuple[Vec2, ...], ...] = ()
    """Each lane's waypoints, from team 0's end to team 1's."""
    waves: MinionWaves | None = None
    powerups: tuple["PowerupSpot", ...] = ()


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
    teams = doc.get("teams", 0)
    if not isinstance(teams, int) or isinstance(teams, bool) or not 0 <= teams <= MAX_TEAMS:
        raise MapError(f"'teams' must be an integer from 0 to {MAX_TEAMS}")
    grid = _parse_layout(doc.get("layout"))
    spawns = tuple(_parse_spawn(s, grid, teams) for s in _tables(doc, "spawns"))
    structures = tuple(_placement(s, teams, "structure") for s in _tables(doc, "structures"))
    dummies = tuple(_placement(s, teams, "dummy") for s in _tables(doc, "dummies"))
    look = MapLook(
        grid.width,
        grid.height,
        bytes(int(ch) if ch != EMPTY else 0 for ch in _layer(doc, "heights", grid, digits=True)),
        _layer(doc, "materials", grid),
        _layer(doc, "decor", grid),
        _void(doc),
    )
    normalized = text.replace("\r\n", "\n").encode()  # same hash whatever the line endings
    content_hash = hashlib.sha256(normalized).hexdigest()[:16]
    lanes = tuple(_lane(t, grid, teams) for t in _tables(doc, "lanes"))
    waves = _waves(doc, lanes)
    powerups = tuple(_powerup_spot(t, grid) for t in _tables(doc, "powerups"))
    return MapData(
        name, tuple(modes), grid, spawns, content_hash, teams, structures, dummies, look,
        lanes, waves, powerups,
    )  # fmt: skip


def _rows(text: object, key: str) -> list[str]:
    if not isinstance(text, str):
        raise MapError(f"{key!r} must be a string")
    rows = [row.strip() for row in text.strip().splitlines()]
    if not rows or not rows[0]:
        raise MapError(f"{key} is empty")
    return rows


def _parse_layout(layout: object) -> Grid:
    rows = _rows(layout, "layout")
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


def _layer(doc: dict[str, Any], key: str, grid: Grid, digits: bool = False) -> str:
    """A visual layer as one string of width*height characters ('.' everywhere if absent)."""
    if key not in doc:
        return EMPTY * (grid.width * grid.height)
    rows = _rows(doc[key], key)
    if len(rows) != grid.height or any(len(r) != grid.width for r in rows):
        raise MapError(f"{key!r} must have the layout's size ({grid.width}x{grid.height})")
    out = "".join(rows)
    if digits and any(ch != EMPTY and not ch.isdigit() for ch in out):
        raise MapError(f"{key!r} may only contain digits and '.'")
    if not out.isascii() or not out.isprintable():
        raise MapError(f"{key!r} may only contain printable ASCII characters")
    return out


def _void(doc: dict[str, Any]) -> str:
    void = doc.get("void", VOIDS[0])
    if void not in VOIDS:
        raise MapError(f"'void' must be one of {', '.join(VOIDS)}")
    return void


def _parse_spawn(table: dict[str, Any], grid: Grid, teams: int) -> SpawnPoint:
    pos = _position(table, "spawn")
    team = table.get("team")
    if team is not None:
        _check_team(team, teams, "spawn")
    if not grid.circle_clear(pos, SPAWN_CLEARANCE):
        raise MapError(f"spawn at ({pos.x}, {pos.y}) is not on open floor")
    return SpawnPoint(pos, team)


LANE_CLEARANCE = 0.4
"""Lanes must leave this much room on each side all along, so minions can walk them straight."""
MAX_WAVE = 12


def _lane(table: dict[str, Any], grid: Grid, teams: int) -> tuple[Vec2, ...]:
    if teams != 2:
        raise MapError("lanes run between two teams: set 'teams = 2'")
    points: object = table.get("points")
    if not isinstance(points, list) or len(points) < 2:  # pyright: ignore[reportUnknownArgumentType]
        raise MapError("each lane needs 'points': at least two [x, y] pairs")
    lane: list[Vec2] = []
    items: list[object] = points  # pyright: ignore[reportUnknownVariableType]
    for point in items:
        pos = _point(point)
        if not grid.circle_clear(pos, LANE_CLEARANCE):
            raise MapError(f"lane point ({pos.x}, {pos.y}) is not on open floor")
        if lane and not grid.segment_clear(lane[-1], pos, LANE_CLEARANCE):
            raise MapError(
                f"lane from ({lane[-1].x}, {lane[-1].y}) to ({pos.x}, {pos.y}) is not clear: "
                "minions walk lanes in straight lines"
            )
        lane.append(pos)
    return tuple(lane)


def _point(point: object) -> Vec2:
    if isinstance(point, list) and len(point) == 2:  # pyright: ignore[reportUnknownArgumentType]
        x, y = point  # pyright: ignore[reportUnknownVariableType]
        if isinstance(x, int | float) and isinstance(y, int | float):
            return Vec2(float(x), float(y))
    raise MapError("lane points must be [x, y] pairs of numbers")


def _waves(doc: dict[str, Any], lanes: tuple[tuple[Vec2, ...], ...]) -> MinionWaves | None:
    table: object = doc.get("minions")
    if table is None:
        return None
    if not isinstance(table, dict) or not lanes:
        raise MapError("'minions' must be a table, on a map with lanes")
    t: dict[str, Any] = table  # pyright: ignore[reportUnknownVariableType]
    kind, first, every, size = (
        t.get("kind"),
        t.get("first_wave", 0.0),
        t.get("every"),
        t.get("per_wave"),
    )
    if not isinstance(kind, str) or not _MAP_ID.fullmatch(kind):
        raise MapError("'minions' needs a 'kind' (a minion id)")
    if not isinstance(first, int | float) or first < 0:
        raise MapError("'first_wave' must be a number of seconds, 0 or more")
    if not isinstance(every, int | float) or every <= 0:
        raise MapError("'every' must be a positive number of seconds")
    if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= MAX_WAVE:
        raise MapError(f"'per_wave' must be an integer from 1 to {MAX_WAVE}")
    return MinionWaves(kind, float(first), float(every), size)


def _placement(table: dict[str, Any], teams: int, what: str) -> Placement:
    if teams == 0:
        raise MapError(f"{what} placements belong to a team: set 'teams' first")
    kind = table.get("kind")
    if not isinstance(kind, str) or not _MAP_ID.fullmatch(kind):
        raise MapError(f"each {what} needs a 'kind' (a {what} id)")
    team = table.get("team")
    _check_team(team, teams, what)
    assert isinstance(team, int)
    return Placement(kind, team, _position(table, what))


@dataclass(frozen=True, slots=True)
class PowerupSpot:
    """Where a power-up of some kind lies when it is up."""

    kind: str
    pos: Vec2


def _powerup_spot(table: dict[str, Any], grid: Grid) -> PowerupSpot:
    kind = table.get("kind")
    if not isinstance(kind, str) or not _MAP_ID.fullmatch(kind):
        raise MapError("each power-up needs a 'kind' (a power-up id)")
    pos = _position(table, "power-up")
    if not grid.circle_clear(pos, 0.3):
        raise MapError(f"power-up at ({pos.x}, {pos.y}) is not on open floor")
    return PowerupSpot(kind, pos)


def _position(table: dict[str, Any], what: str) -> Vec2:
    x, y = table.get("x"), table.get("y")
    if not isinstance(x, int | float) or not isinstance(y, int | float):
        raise MapError(f"each {what} needs numeric 'x' and 'y'")
    return Vec2(float(x), float(y))


def _check_team(team: object, teams: int, what: str) -> None:
    if not isinstance(team, int) or isinstance(team, bool):
        raise MapError(f"{what} 'team' must be an integer")
    if teams and not 0 <= team < teams:
        raise MapError(f"{what} team {team} does not exist (the map has {teams} teams)")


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
