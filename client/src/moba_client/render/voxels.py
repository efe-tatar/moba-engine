"""Turns the map grid into a block terrain mesh.

Each cell is a column of blocks. Only faces next to empty space are emitted, and every
vertex gets an ambient-occlusion factor from the blocks around it (darker in corners).
World axes: x = grid x, y = up, z = grid y.
"""

from collections.abc import Iterator

import numpy as np
from numpy.typing import NDArray

from moba_client.render.textures import Tile, tile_uv
from moba_shared.grid import Cell, Grid

ISLAND_DEPTH = 3
"""Blocks below the floor surface; the island floats over the void."""
WALL_HEIGHT = 1
"""Blocks above the floor surface for wall cells."""

VERTEX_FLOATS = 9  # position (3), uv (2), normal (3), ambient occlusion (1)
AO_LEVELS = (0.5, 0.68, 0.84, 1.0)

type Block = tuple[int, int, int]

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


class BlockWorld:
    """Which blocks exist. Block (x, y, z) fills [x, x+1) x [y, y+1) x [z, z+1)."""

    def __init__(self, grid: Grid) -> None:
        self.grid = grid

    def top(self, x: int, z: int) -> int | None:
        """Layer index of the top block of a column, or None if the column is empty."""
        match self.grid.cell(x, z) if self.grid.in_bounds(x, z) else Cell.VOID:
            case Cell.FLOOR:
                return -1
            case Cell.WALL:
                return WALL_HEIGHT - 1
            case Cell.VOID:
                return None

    def solid(self, x: int, y: int, z: int) -> bool:
        top = self.top(x, z)
        return top is not None and -ISLAND_DEPTH <= y <= top

    def blocks(self) -> Iterator[Block]:
        for z in range(self.grid.height):
            for x in range(self.grid.width):
                top = self.top(x, z)
                if top is not None:
                    for y in range(-ISLAND_DEPTH, top + 1):
                        yield x, y, z

    def tile(self, block: Block, normal: Block) -> Tile:
        x, y, z = block
        top = self.top(x, z)
        if self.grid.cell(x, z) is Cell.WALL and y >= 0:
            return Tile.BRICK
        if y == top:  # grass-covered floor block
            if normal[1] > 0:
                return Tile.GRASS_TOP
            return Tile.DIRT if normal[1] < 0 else Tile.GRASS_SIDE
        return Tile.STONE if y == -ISLAND_DEPTH else Tile.DIRT


def build_terrain(grid: Grid) -> NDArray[np.float32]:
    """Vertex data (6 vertices per visible face, VERTEX_FLOATS floats each)."""
    world = BlockWorld(grid)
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
    return np.array(out, dtype=np.float32)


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
