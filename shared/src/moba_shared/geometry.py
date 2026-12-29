"""2D math on the ground plane."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Vec2:
    """A point or direction on the ground plane, in cells (1.0 = one grid cell)."""

    x: float
    y: float

    def __add__(self, other: Vec2) -> Vec2:
        return Vec2(self.x + other.x, self.y + other.y)

    def __sub__(self, other: Vec2) -> Vec2:
        return Vec2(self.x - other.x, self.y - other.y)

    def __mul__(self, k: float) -> Vec2:
        return Vec2(self.x * k, self.y * k)

    def length(self) -> float:
        return math.hypot(self.x, self.y)

    def distance_to(self, other: Vec2) -> float:
        return math.hypot(self.x - other.x, self.y - other.y)

    @staticmethod
    def from_angle(radians: float) -> Vec2:
        """Unit vector pointing in this direction."""
        return Vec2(math.cos(radians), math.sin(radians))

    def angle(self) -> float:
        """Direction in radians (0 = +x, counter-clockwise towards +y)."""
        return math.atan2(self.y, self.x)
