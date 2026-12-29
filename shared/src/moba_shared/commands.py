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


type Command = MoveCommand | StopCommand
