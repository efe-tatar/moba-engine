"""The flat cell grid all game logic runs on. Height exists only in the client."""

import math
from enum import IntEnum

from moba_shared.geometry import Vec2

type CellCoord = tuple[int, int]


class Cell(IntEnum):
    FLOOR = 0
    WALL = 1
    """Blocks movement and sight."""
    VOID = 2
    """Blocks movement but not sight (pits, chasms)."""
    OBSTACLE = 3
    """Blocks movement only: projectiles fly over it (turret bases, low props)."""


class Grid:
    """Cell (cx, cy) covers the square [cx, cx+1) x [cy, cy+1). Outside the grid is wall."""

    def __init__(self, width: int, height: int, cells: bytes) -> None:
        if len(cells) != width * height:
            raise ValueError("cell count does not match grid size")
        self.width = width
        self.height = height
        self._cells = cells

    def in_bounds(self, cx: int, cy: int) -> bool:
        return 0 <= cx < self.width and 0 <= cy < self.height

    def cell(self, cx: int, cy: int) -> Cell:
        if not self.in_bounds(cx, cy):
            return Cell.WALL
        return Cell(self._cells[cy * self.width + cx])

    def is_walkable(self, cx: int, cy: int) -> bool:
        return self.in_bounds(cx, cy) and self._cells[cy * self.width + cx] == Cell.FLOOR

    @staticmethod
    def cell_of(p: Vec2) -> CellCoord:
        return math.floor(p.x), math.floor(p.y)

    @staticmethod
    def cell_center(c: CellCoord) -> Vec2:
        return Vec2(c[0] + 0.5, c[1] + 0.5)

    def circle_clear(self, p: Vec2, radius: float, over_void: bool = False) -> bool:
        """True if a circle at p overlaps no unwalkable cell (touching is allowed).

        With over_void, void cells do not count: what a pulled unit may be dragged across.
        """
        r2 = radius * radius
        for cy in range(math.floor(p.y - radius), math.floor(p.y + radius) + 1):
            for cx in range(math.floor(p.x - radius), math.floor(p.x + radius) + 1):
                if self.is_walkable(cx, cy):
                    continue
                if over_void and self.cell(cx, cy) is Cell.VOID:
                    continue
                nx = min(max(p.x, cx), cx + 1)
                ny = min(max(p.y, cy), cy + 1)
                if (p.x - nx) ** 2 + (p.y - ny) ** 2 < r2:
                    return False
        return True

    def segment_clear(self, a: Vec2, b: Vec2, radius: float, step: float = 0.1) -> bool:
        """True if a circle can slide in a straight line from a to b without hitting terrain."""
        samples = max(1, math.ceil(a.distance_to(b) / step))
        d = b - a
        return all(self.circle_clear(a + d * (i / samples), radius) for i in range(samples + 1))

    def nearest_walkable_cell(self, p: Vec2) -> CellCoord | None:
        """The walkable cell closest to p (p itself may be in a wall or outside the grid)."""
        cx, cy = self.cell_of(p)
        if self.is_walkable(cx, cy):
            return cx, cy
        cx = min(max(cx, 0), self.width - 1)
        cy = min(max(cy, 0), self.height - 1)
        if self.is_walkable(cx, cy):
            return cx, cy
        for ring in range(1, max(self.width, self.height)):
            candidates = [
                (x, y)
                for y in range(cy - ring, cy + ring + 1)
                for x in range(cx - ring, cx + ring + 1)
                if max(abs(x - cx), abs(y - cy)) == ring and self.is_walkable(x, y)
            ]
            if candidates:
                return min(candidates, key=lambda c: self.cell_center(c).distance_to(p))
        return None
