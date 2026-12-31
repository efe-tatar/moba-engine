"""Turns the map into a block terrain mesh.

Each cell is a column of blocks. Its top comes from the map's height layer (and walls stand
on top of that); its underside gets thinner towards the void, so islands and ship hulls
taper. On a map whose void is water, hulls, rafts and rocks go down into the sea instead
(planks stay thin: gangplanks hang above it). Only faces next to empty space are emitted,
and every vertex gets an ambient-occlusion factor from the blocks around it (darker in
corners).
World axes: x = grid x, y = up, z = grid y.
"""

from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from moba_client.render.textures import Tile, tile_uv
from moba_shared.grid import Cell
from moba_shared.map_data import EMPTY, MapData

VERTEX_FLOATS = 9  # position (3), uv (2), normal (3), ambient occlusion (1)
AO_LEVELS = (0.5, 0.68, 0.84, 1.0)
DEEP = -40
"""Bottom of support pillars and rock spires: far down in the mist."""
SLAB = 0.5
"""Height of a half step (decor 's')."""
WATER_Y = -0.55
"""Height of the sea surface, on maps whose void is water."""
SEA_FLOOR = -3
"""Bottom layer of hulls and rocks that stand in the water (hidden under it)."""

type Block = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class Material:
    top: Tile
    side: Tile
    under: Tile
    """Blocks below the surface one."""
    depth: int
    """Blocks of thickness under the surface (the most, with taper)."""
    taper: bool = False
    """Thinner near the void: the round underside of an island or a hull."""
    wall_height: int = 1
    """Blocks above the surface, when the cell is a wall."""


MATERIALS: dict[str, Material] = {
    "g": Material(Tile.GRASS_TOP, Tile.GRASS_SIDE, Tile.DIRT, 4, taper=True),
    "c": Material(Tile.COBBLE, Tile.COBBLE, Tile.STONE, 5, taper=True),
    "p": Material(Tile.PLANKS, Tile.PLANKS, Tile.BEAMS, 1),
    "w": Material(Tile.DECK, Tile.DARK_PLANKS, Tile.DARK_PLANKS, 4, taper=True),
    "d": Material(Tile.DARK_PLANKS, Tile.DARK_PLANKS, Tile.DARK_PLANKS, 4, taper=True),
    "b": Material(Tile.BRICK, Tile.BRICK, Tile.STONE, 4, taper=True),
    "x": Material(Tile.CRATE, Tile.CRATE, Tile.BEAMS, 1),
    "l": Material(Tile.LOG_TOP, Tile.LOG_SIDE, Tile.LOG_SIDE, 1, wall_height=2),
    "k": Material(Tile.PLANKS, Tile.DARK_PLANKS, Tile.DARK_PLANKS, 1, wall_height=2),
}
DEFAULT_FLOOR = "g"
DEFAULT_WALL = "b"

# Each face: normal and its 4 corners (unit-cube offsets), counter-clockwise seen from
# outside, ordered bottom-left, bottom-right, top-right, top-left in texture space.
FACES: tuple[tuple[Block, tuple[Block, Block, Block, Block]], ...] = (
    ((0, 1, 0), ((0, 1, 1), (1, 1, 1), (1, 1, 0), (0, 1, 0))),
    ((0, -1, 0), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1))),
    ((1, 0, 0), ((1, 0, 1), (1, 0, 0), (1, 1, 0), (1, 1, 1))),
    ((-1, 0, 0), ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0))),
    ((0, 0, 1), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))),
    ((0, 0, -1), ((1, 0, 0), (0, 0, 0), (0, 1, 0), (1, 1, 0))),
)
_CORNER_UVS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


class MapError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Column:
    top: int
    """Layer of the top block."""
    bottom: int
    surface: int
    """Layer of the walkable surface block (the floor under a wall)."""
    ground: Material
    wall: Material | None
    thickness: int
    """Blocks of `ground` material from the surface down; below that is pillar or rock."""
    spire: bool = False


class BlockWorld:
    """Which blocks exist. Block (x, y, z) fills [x, x+1) x [y, y+1) x [z, z+1)."""

    def __init__(self, map_data: MapData) -> None:
        self.map = map_data
        self.grid = map_data.grid
        self.look = map_data.look
        for ch in set(self.look.materials) - {EMPTY}:
            if ch not in MATERIALS:
                raise MapError(f"unknown material {ch!r} (known: {''.join(MATERIALS)})")
        self.water = self.look.void == "water"
        self._void_distance = self._distances_to_void()
        self._void_levels = self._levels_over_void()
        self._columns = {
            (x, z): c
            for z in range(self.grid.height)
            for x in range(self.grid.width)
            if (c := self._column(x, z)) is not None
        }

    def column(self, x: int, z: int) -> Column | None:
        return self._columns.get((x, z))

    def surface(self, x: float, z: float) -> float:
        """Height units stand at, at a point on the ground.

        Over the void, the level of the nearest floor: what a unit dragged across it, or a
        projectile flying over it, stays at.
        """
        cx, cz = int(np.floor(x)), int(np.floor(z))
        if not self.grid.in_bounds(cx, cz):
            return 0.0
        if self.grid.cell(cx, cz) is Cell.VOID:
            return float(self._void_levels[cz][cx])
        level = float(self.look.level(cx, cz))
        return level + SLAB if self.look.prop(cx, cz) == "s" else level

    def top(self, x: int, z: int) -> int | None:
        """Layer index of the top block of a column, or None if the column is empty."""
        c = self._columns.get((x, z))
        return c.top if c else None

    def in_water(self, x: int, z: int) -> bool:
        """True if the column reaches down into the sea (the water foams around it)."""
        c = self._columns.get((x, z))
        return self.water and c is not None and c.bottom < WATER_Y

    def solid(self, x: int, y: int, z: int) -> bool:
        c = self._columns.get((x, z))
        return c is not None and c.bottom <= y <= c.top

    def blocks(self) -> Iterator[Block]:
        for (x, z), c in self._columns.items():
            for y in range(c.bottom, c.top + 1):
                yield x, y, z

    def tile(self, block: Block, normal: Block) -> Tile:
        x, y, z = block
        c = self._columns[(x, z)]
        if c.spire:
            return Tile.STONE
        if c.wall is not None and y > c.surface:
            return c.wall.top if y == c.top and normal[1] > 0 else c.wall.side
        if y == c.surface:
            return c.ground.top if normal[1] > 0 else c.ground.side
        if y > c.surface - c.thickness:
            return c.ground.under
        return Tile.BRICK  # a support pillar

    def _column(self, x: int, z: int) -> Column | None:
        cell = self.grid.cell(x, z)
        prop = self.look.prop(x, z)
        if cell is Cell.VOID:
            if prop != "R":
                return None
            stone = MATERIALS["b"]
            if self.water:  # rocks just out of the sea
                top = -((x * 7 + z * 13) % 2)
                return Column(top, SEA_FLOOR, top, stone, None, 1, spire=True)
            top = -3 - (x * 7 + z * 13) % 4  # rock spires rise to different depths
            return Column(top, DEEP, top, stone, None, 1, spire=True)
        surface = self.look.level(x, z) - 1
        ground = self._ground_material(x, z)
        wall = None
        top = surface
        if cell is Cell.WALL:
            wall = MATERIALS[_or(self.look.material(x, z), DEFAULT_WALL)]
            top = surface + wall.wall_height
        thickness = ground.depth
        if ground.taper and self.water:
            thickness = surface - SEA_FLOOR + 1  # the hull goes down into the sea
        elif ground.taper:
            thickness = min(thickness, 1 + self._void_distance[z][x])
        bottom = DEEP if prop == "P" else surface - thickness + 1
        return Column(top, bottom, surface, ground, wall, thickness)

    def _ground_material(self, x: int, z: int) -> Material:
        """A floor's own material; under a wall, the most common floor material around it."""
        if self.grid.cell(x, z) is not Cell.WALL:
            return MATERIALS[_or(self.look.material(x, z), DEFAULT_FLOOR)]
        counts: dict[str, int] = {}
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            nx, nz = x + dx, z + dz
            if self.grid.in_bounds(nx, nz) and self.grid.cell(nx, nz) in (
                Cell.FLOOR,
                Cell.OBSTACLE,
            ):
                key = _or(self.look.material(nx, nz), DEFAULT_FLOOR)
                counts[key] = counts.get(key, 0) + 1
        best = max(sorted(counts), key=lambda k: counts[k], default=DEFAULT_FLOOR)
        return MATERIALS[best]

    def _levels_over_void(self) -> list[list[int]]:
        """For each void cell, the level of the nearest floor (spreading out from the land)."""
        w, h = self.grid.width, self.grid.height
        levels = [[-1] * w for _ in range(h)]
        queue: deque[tuple[int, int]] = deque()
        for z in range(h):
            for x in range(w):
                if self.grid.cell(x, z) is not Cell.VOID:
                    levels[z][x] = self.look.level(x, z)
                    queue.append((x, z))
        while queue:
            x, z = queue.popleft()
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, nz = x + dx, z + dz
                if 0 <= nx < w and 0 <= nz < h and levels[nz][nx] < 0:
                    levels[nz][nx] = levels[z][x]
                    queue.append((nx, nz))
        return [[max(level, 0) for level in row] for row in levels]

    def _distances_to_void(self) -> list[list[int]]:
        """Steps (8 directions) from each cell to the nearest void or map edge."""
        w, h = self.grid.width, self.grid.height
        far = w + h
        dist = [[far] * w for _ in range(h)]
        queue: deque[tuple[int, int]] = deque()
        for z in range(h):
            for x in range(w):
                edge = x in (0, w - 1) or z in (0, h - 1)
                if self.grid.cell(x, z) is Cell.VOID or edge:
                    dist[z][x] = 0
                    queue.append((x, z))
        while queue:
            x, z = queue.popleft()
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    nx, nz = x + dx, z + dz
                    if 0 <= nx < w and 0 <= nz < h and dist[nz][nx] > dist[z][x] + 1:
                        dist[nz][nx] = dist[z][x] + 1
                        queue.append((nx, nz))
        return dist


def _or(ch: str, default: str) -> str:
    return default if ch == EMPTY else ch


def build_terrain(map_data: MapData) -> NDArray[np.float32]:
    """Vertex data (6 vertices per visible face, VERTEX_FLOATS floats each)."""
    world = BlockWorld(map_data)
    out: list[float] = []
    for block in world.blocks():
        bx, by, bz = block
        for normal, corners in FACES:
            nx, ny, nz = normal
            if world.solid(bx + nx, by + ny, bz + nz):
                continue  # hidden face
            if ny < 0:
                continue  # the camera never looks at the underside
            u0, v0, u1, v1 = tile_uv(world.tile(block, normal))
            aos = [_corner_ao(world, block, normal, c) for c in corners]
            verts = [
                (bx + cx, by + cy, bz + cz, u0 + (u1 - u0) * cu, v0 + (v1 - v0) * cv, ao)
                for (cx, cy, cz), (cu, cv), ao in zip(corners, _CORNER_UVS, aos, strict=True)
            ]
            # Split the quad along the diagonal that keeps the AO gradient smooth.
            order = (0, 1, 2, 0, 2, 3) if aos[0] + aos[2] >= aos[1] + aos[3] else (1, 2, 3, 1, 3, 0)
            for i in order:
                x, y, z, u, v, ao = verts[i]
                out += (x, y, z, u, v, nx, ny, nz, ao)
    _slabs(world, out)
    return np.array(out, dtype=np.float32)


def _slabs(world: BlockWorld, out: list[float]) -> None:
    """Half-height steps (decor 's') on top of their cell's surface."""
    grid = world.grid
    for z in range(grid.height):
        for x in range(grid.width):
            column = world.column(x, z)
            if world.look.prop(x, z) != "s" or column is None or column.wall is not None:
                continue
            level = column.surface + 1
            for normal, corners in FACES:
                nx, ny, nz = normal
                if ny < 0 or (ny == 0 and world.solid(x + nx, level, z + nz)):
                    continue
                tile = column.ground.top if ny > 0 else column.ground.side
                u0, v0, u1, v1 = tile_uv(tile)
                v_top = v0 + (v1 - v0) * SLAB
                for i in (0, 1, 2, 0, 2, 3):
                    cx, cy, cz = corners[i]
                    cu, cv = _CORNER_UVS[i]
                    ao = 1.0 if ny > 0 or cy else AO_LEVELS[2]
                    out += (
                        x + cx, level + cy * SLAB, z + cz,
                        u0 + (u1 - u0) * cu, v0 + (v_top - v0) * cv,
                        nx, ny, nz, ao,
                    )  # fmt: skip


def _corner_ao(world: BlockWorld, block: Block, normal: Block, corner: Block) -> float:
    """Classic voxel AO: count the blocks touching this corner in front of the face."""
    front = tuple(b + n for b, n in zip(block, normal, strict=True))
    axes = [i for i in range(3) if normal[i] == 0]
    d = [0, 0, 0]
    for i in axes:
        d[i] = 1 if corner[i] == 1 else -1

    def solid(offsets: tuple[int, ...]) -> bool:
        return world.solid(*(f + o for f, o in zip(front, offsets, strict=True)))

    a, b = axes
    side1 = solid(tuple(d[i] if i == a else 0 for i in range(3)))
    side2 = solid(tuple(d[i] if i == b else 0 for i in range(3)))
    corner_block = solid(tuple(d[i] if i in (a, b) else 0 for i in range(3)))
    level = 0 if side1 and side2 else 3 - (side1 + side2 + corner_block)
    return AO_LEVELS[level]
