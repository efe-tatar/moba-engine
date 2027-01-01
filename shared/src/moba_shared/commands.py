"""Orders given to units. Clients send these; the server checks who may give them."""

from dataclasses import dataclass

from moba_shared.geometry import Vec2


@dataclass(frozen=True, slots=True)
class MoveCommand:
    unit_id: int
    target: Vec2


@dataclass(frozen=True, slots=True)
class StopCommand:
    unit_id: int


@dataclass(frozen=True, slots=True)
class AttackCommand:
    """Chase a unit and keep hitting it with basic attacks."""

    unit_id: int
    target_id: int


@dataclass(frozen=True, slots=True)
class CastCommand:
    unit_id: int
    slot: int
    target: Vec2
    """Cursor position; each ability decides how to use it (direction, point...)."""


@dataclass(frozen=True, slots=True)
class AttackMoveCommand:
    """Walk to a point; on the way, fight the nearest enemy that comes in reach, then go on."""

    unit_id: int
    target: Vec2


type Command = MoveCommand | StopCommand | AttackCommand | CastCommand | AttackMoveCommand
