"""Ability building blocks, as read from data files.

An ability is a list of effects. Some effects contain more effects (a projectile's
`on_hit`, an area's targets, a delay), so abilities are small trees:

    [[effects]]
    type = "projectile"
    speed = 16
      [[effects.on_hit]]
      type = "damage"
      amount = 70
"""

import math
from dataclasses import dataclass
from enum import IntEnum
from typing import Literal

from moba_shared.data_reader import DataError, Table


class Visual(IntEnum):
    """How the client draws a projectile or area. Data files use the lowercase name."""

    NONE = 0
    FIREBALL = 1
    FIRE_SPIT = 2
    FLAME = 3
    EMBER = 4
    HOOK = 5
    SHOCKWAVE = 6
    TURRET_BOLT = 7


@dataclass(frozen=True, slots=True)
class Damage:
    amount: float


@dataclass(frozen=True, slots=True)
class DamageOverTime:
    amount: float
    """Total damage, spread evenly over the duration."""
    duration: float


@dataclass(frozen=True, slots=True)
class Projectile:
    speed: float
    radius: float
    range: float
    pierce: bool
    """True: passes through and hits every enemy once. False: stops at the first hit."""
    visual: Visual
    on_hit: "tuple[Effect, ...]"


@dataclass(frozen=True, slots=True)
class Area:
    shape: Literal["circle", "cone"]
    radius: float
    angle: float
    """Cone width in radians (circle: ignored)."""
    at: Literal["target", "caster"]
    visual: Visual
    effects: "tuple[Effect, ...]"
    """Run once for every enemy inside."""


@dataclass(frozen=True, slots=True)
class Dash:
    speed: float
    """Moves the caster in a straight line to the target point; walls stop it."""


@dataclass(frozen=True, slots=True)
class Delay:
    seconds: float
    warning_radius: float
    """Radius of the warning circle shown on the target point (0 = none)."""
    effects: "tuple[Effect, ...]"


@dataclass(frozen=True, slots=True)
class Pull:
    """Drags the target to the caster's side."""

    speed: float


@dataclass(frozen=True, slots=True)
class SpeedChange:
    """Multiplies movement speed for a while (above 1: faster, below 1: slower)."""

    multiplier: float
    duration: float


@dataclass(frozen=True, slots=True)
class Stun:
    """The target cannot move, attack or cast for a while."""

    duration: float


@dataclass(frozen=True, slots=True)
class EmpowerAttack:
    """The caster's next basic attack (within `duration`) also runs `effects` on its target."""

    duration: float
    reset: bool
    """Makes the next attack available right away."""
    effects: "tuple[Effect, ...]"


type Effect = (
    Damage
    | DamageOverTime
    | Projectile
    | Area
    | Dash
    | Delay
    | Pull
    | SpeedChange
    | Stun
    | EmpowerAttack
)

EFFECT_TYPES = (
    "damage", "damage_over_time", "projectile", "area", "dash", "delay", "pull", "speed",
    "stun", "empower_attack",
)  # fmt: skip
"""Status effects (speed, stun, empower_attack...) apply to the unit an effect is aimed at:
the unit hit inside `on_hit` or `area` effects, otherwise the caster."""


def parse_effects(tables: list[Table]) -> tuple[Effect, ...]:
    return tuple(parse_effect(t) for t in tables)


def parse_effect(t: Table) -> Effect:
    kind = t.string("type", choices=EFFECT_TYPES)
    effect: Effect
    match kind:
        case "damage":
            effect = Damage(t.number("amount", minimum=0))
        case "damage_over_time":
            effect = DamageOverTime(
                t.number("amount", minimum=0), t.number("duration", minimum=0.01)
            )
        case "projectile":
            effect = Projectile(
                speed=t.number("speed", minimum=0.1),
                radius=t.number("radius", 0.25, minimum=0.01),
                range=t.number("range", minimum=0.1),
                pierce=t.boolean("pierce", False),
                visual=parse_visual(t),
                on_hit=parse_effects(t.tables("on_hit")),
            )
        case "area":
            shape = t.string("shape", "circle", choices=("circle", "cone"))
            at = t.string("at", "target", choices=("target", "caster"))
            effect = Area(
                shape="cone" if shape == "cone" else "circle",
                radius=t.number("radius", minimum=0.1),
                angle=math.radians(t.number("angle", 360, minimum=1)),
                at="caster" if at == "caster" else "target",
                visual=parse_visual(t),
                effects=parse_effects(t.tables("effects")),
            )
        case "dash":
            effect = Dash(t.number("speed", minimum=0.1))
        case "pull":
            effect = Pull(t.number("speed", minimum=0.1))
        case "speed":
            multiplier = t.number("multiplier", minimum=0)
            effect = SpeedChange(multiplier, t.number("duration", minimum=0.01))
        case "stun":
            effect = Stun(t.number("duration", minimum=0.01))
        case "empower_attack":
            effect = EmpowerAttack(
                duration=t.number("duration", minimum=0.01),
                reset=t.boolean("reset", True),
                effects=parse_effects(t.tables("effects")),
            )
        case _:  # "delay"
            effect = Delay(
                seconds=t.number("seconds", minimum=0),
                warning_radius=t.number("warning_radius", 0, minimum=0),
                effects=parse_effects(t.tables("effects")),
            )
    t.done()
    return effect


def parse_visual(t: Table) -> Visual:
    names = tuple(v.name.lower() for v in Visual)
    name = t.string("visual", "none", choices=names)
    try:
        return Visual[name.upper()]
    except KeyError:  # pragma: no cover - guarded by choices
        raise DataError(f"{t.where}: unknown visual {name!r}") from None
