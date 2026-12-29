"""Units: anything that exists in the world (heroes now; minions, turrets... later)."""

from dataclasses import dataclass, field

from moba_shared.geometry import Vec2


@dataclass(slots=True)
class Unit:
    id: int
    team: int
    pos: Vec2
    radius: float = 0.4
    """Collision radius in cells. Must stay below 0.5 to fit through 1-cell corridors."""
    speed: float = 4.0
    """Movement speed in cells per second."""
    facing: float = 0.0
    """Direction the unit looks at, in radians."""
    path: list[Vec2] = field(default_factory=list[Vec2])
    """Remaining waypoints; empty when standing still."""
