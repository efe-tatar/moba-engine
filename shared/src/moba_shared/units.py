"""Units and other things that live in the simulation."""

from dataclasses import dataclass, field
from enum import IntEnum

from moba_shared.effects import Effect, Visual
from moba_shared.game_data import AttackDef
from moba_shared.geometry import Vec2


@dataclass(slots=True)
class Pool:
    """A resource a unit has right now (mana, energy, ...)."""

    resource: str
    value: float
    max: float
    regen: float
    start: float


@dataclass(slots=True)
class AbilitySlot:
    ability: str
    """Ability id; can be swapped at runtime (items, power-ups...)."""
    ready_at: float = 0.0


@dataclass(slots=True)
class DamageOverTimeStatus:
    per_second: float
    until: float
    source: int


@dataclass(slots=True)
class SpeedStatus:
    multiplier: float
    until: float


@dataclass(slots=True)
class ShieldStatus:
    amount: float
    """Damage it can still absorb."""
    until: float


@dataclass(slots=True)
class Orb:
    """A hero's orb. It sticks to a unit, flies somewhere, or rests where it landed."""

    owner: int
    pos: Vec2
    leash: float
    """If the owner gets this far from the resting orb, it flies back to them."""
    return_speed: float
    attached: int | None = None
    """Unit it sticks to (moves with it)."""
    flying_to: Vec2 | None = None
    follow: int | None = None
    """Unit it flies towards; it sticks to it on arrival."""
    speed: float = 0.0
    """Speed of the current flight."""


@dataclass(slots=True)
class LiveZone:
    team: int
    caster: int
    center: Vec2
    radius: float
    until: float
    next_at: float
    interval: float
    allies: tuple[Effect, ...]
    enemies: tuple[Effect, ...]


@dataclass(slots=True)
class AttackModifier:
    """Extra effects for the next basic attack."""

    until: float
    effects: tuple[Effect, ...]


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
    move_goal: Vec2 | None = None
    """Where the last move order wanted to go (kept to resume after a dash)."""

    hero: str | None = None
    structure: str | None = None
    """Structure id for turrets and the like: they never move and shrug off crowd control."""
    dummy: str | None = None
    """Dummy id for training dummies: they cannot die, and go back to `home` when left alone."""
    home: Vec2 | None = None
    minion: str | None = None
    """Minion id for lane soldiers: they walk `lane` and fight what they meet."""
    lane: tuple[Vec2, ...] = ()
    """A minion's waypoints, in the order it walks them (towards the enemy's end)."""
    died_at: float = 0.0
    disturbed_at: float = 0.0
    """Last time it was hurt, or was still stunned, slowed, burning or being moved."""
    max_health: float = 100.0
    health: float = 100.0
    health_regen: float = 0.0
    dead: bool = False
    pools: list[Pool] = field(default_factory=list[Pool])
    slots: list[AbilitySlot] = field(default_factory=list[AbilitySlot])
    dots: list[DamageOverTimeStatus] = field(default_factory=list[DamageOverTimeStatus])

    attack: AttackDef | None = None
    attack_target: int | None = None
    attack_ready_at: float = 0.0
    windup_until: float | None = None
    repath_at: float = 0.0
    dash_to: Vec2 | None = None
    dash_speed: float = 0.0
    forced: bool = False
    """The current dash is not the unit's own (it is being pulled)."""
    speed_changes: list[SpeedStatus] = field(default_factory=list[SpeedStatus])
    stunned_until: float = 0.0
    empowered: AttackModifier | None = None
    shields: list[ShieldStatus] = field(default_factory=list[ShieldStatus])
    orb: Orb | None = None
    action: int = 0
    """The last Action this unit started (what the client animates)."""
    actions: int = 0
    """How many actions it has started: a new one shows as a change, even of the same kind."""
    damaged_by: dict[int, float] = field(default_factory=dict[int, float])
    """Unit id -> last time it hurt this unit (for assists)."""

    def pool(self, resource: str) -> Pool | None:
        return next((p for p in self.pools if p.resource == resource), None)

    def current_speed(self) -> float:
        speed = self.speed
        for change in self.speed_changes:
            speed *= change.multiplier
        return speed

    def stunned(self, now: float) -> bool:
        return now < self.stunned_until

    def shield(self) -> float:
        return sum(s.amount for s in self.shields)

    def act(self, action: "Action") -> None:
        self.action = action
        self.actions += 1


@dataclass(slots=True)
class LiveProjectile:
    id: int
    owner: int
    team: int
    pos: Vec2
    direction: Vec2
    speed: float
    radius: float
    remaining: float
    """Distance left before it fizzles out."""
    pierce: bool
    visual: Visual
    on_hit: tuple[Effect, ...]
    homing_target: int | None = None
    """Basic attacks follow their target and always hit (unless it dies first)."""
    hit: set[int] = field(default_factory=set[int])
    """Units already hit (piercing projectiles hit each unit once)."""


class Action(IntEnum):
    """Something a unit does that the client animates."""

    NONE = 0
    ATTACK = 1
    """A basic attack starts winding up."""
    CAST = 2
    """An ability is cast."""


class EventKind(IntEnum):
    BURST = 1
    """An area effect going off."""
    WARNING = 2
    """Something will hit this area soon."""


@dataclass(frozen=True, slots=True)
class VisualEvent:
    """Something the client should show once: explosions, warnings..."""

    id: int
    tick: int
    kind: EventKind
    visual: Visual
    pos: Vec2
    radius: float
    direction: float
    """Radians; for cones."""
    angle: float
    """Cone width in radians (2*pi for circles)."""
    duration: float
