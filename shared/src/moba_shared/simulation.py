"""The game simulation: advances the world one fixed tick at a time.

It never reads the clock, does no I/O and uses no randomness of its own, so the same
commands always give the same result. That makes it easy to test and to run on the server.
"""

from moba_shared.commands import Command, MoveCommand, StopCommand
from moba_shared.constants import TICK_DT
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData
from moba_shared.pathfinding import find_path
from moba_shared.units import Unit


class Simulation:
    def __init__(self, map_data: MapData, dt: float = TICK_DT) -> None:
        self.map = map_data
        self.dt = dt
        self.tick = 0
        self.units: dict[int, Unit] = {}
        self._pending: list[Command] = []
        self._next_id = 1

    def spawn_unit(self, team: int, pos: Vec2, radius: float = 0.4, speed: float = 4.0) -> Unit:
        if not self.map.grid.circle_clear(pos, radius):
            raise ValueError(f"cannot spawn a unit inside terrain at ({pos.x}, {pos.y})")
        unit = Unit(self._next_id, team, pos, radius=radius, speed=speed)
        self.units[unit.id] = unit
        self._next_id += 1
        return unit

    def remove_unit(self, unit_id: int) -> None:
        self.units.pop(unit_id, None)

    def submit(self, command: Command) -> None:
        """Queue a command; it takes effect at the start of the next step."""
        self._pending.append(command)

    def step(self) -> None:
        for command in self._pending:
            self._apply(command)
        self._pending.clear()
        for unit in self.units.values():
            self._move(unit)
        self.tick += 1

    def _apply(self, command: Command) -> None:
        unit = self.units.get(command.unit_id)
        if unit is None:
            return  # the unit may have died since the command was sent
        match command:
            case MoveCommand(target=target):
                unit.path = find_path(self.map.grid, unit.pos, target, unit.radius)
            case StopCommand():
                unit.path.clear()

    def _move(self, unit: Unit) -> None:
        budget = unit.speed * self.dt
        while budget > 0 and unit.path:
            target = unit.path[0]
            to_target = target - unit.pos
            distance = to_target.length()
            if distance > 0:
                unit.facing = to_target.angle()
            if distance <= budget:
                unit.pos = target
                unit.path.pop(0)
                budget -= distance
            else:
                unit.pos = unit.pos + to_target * (budget / distance)
                budget = 0
