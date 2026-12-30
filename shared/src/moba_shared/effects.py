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
    ORB = 8
    """A hero's orb (sent in snapshots like a projectile that never ends)."""
    ORB_BOLT = 9
    ORB_PULSE = 10
    ORB_ZONE = 11
    ORB_COLLAPSE = 12
    ORB_HELD = 13
    """An orb stuck to a unit: sent at that unit's position, drawn circling it."""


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
    at: "Anchor"
    visual: Visual
    effects: "tuple[Effect, ...]"
    """Run once for every enemy inside."""


type Anchor = Literal["target", "caster", "orb"]
"""Where an area is centred: the target point, the caster, or the caster's orb."""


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
    """Drags the target to the caster's side, or (inside an area) to the area's centre."""

    speed: float
    toward: Literal["caster", "center"] = "caster"


@dataclass(frozen=True, slots=True)
class OrbMove:
    """Sends the caster's orb flying to the target point, where it stays."""

    speed: float


@dataclass(frozen=True, slots=True)
class OrbAttach:
    """Sends the caster's orb to the ally nearest the target point (or the caster), where it
    sticks. `effects` run on that ally straight away."""

    speed: float
    effects: "tuple[Effect, ...]"


@dataclass(frozen=True, slots=True)
class Shield:
    """Absorbs damage before health does, for a while."""

    amount: float
    duration: float


@dataclass(frozen=True, slots=True)
class Zone:
    """An area that stays for a while and keeps working on whoever is inside."""

    radius: float
    duration: float
    at: Anchor
    interval: float
    """Seconds between two runs of the effects on the units inside."""
    visual: Visual
    allies: "tuple[Effect, ...]"
    """Run on every ally inside (the caster included), each interval."""
    enemies: "tuple[Effect, ...]"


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
    | OrbMove
    | OrbAttach
    | Shield
    | Zone
)

EFFECT_TYPES = (
    "damage", "damage_over_time", "projectile", "area", "dash", "delay", "pull", "speed",
    "stun", "empower_attack", "orb_move", "orb_attach", "shield", "zone",
)  # fmt: skip
ANCHORS = ("target", "caster", "orb")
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
            effect = Area(
                shape="cone" if shape == "cone" else "circle",
                radius=t.number("radius", minimum=0.1),
                angle=math.radians(t.number("angle", 360, minimum=1)),
                at=_anchor(t),
                visual=parse_visual(t),
                effects=parse_effects(t.tables("effects")),
            )
        case "dash":
            effect = Dash(t.number("speed", minimum=0.1))
        case "pull":
            toward = t.string("toward", "caster", choices=("caster", "center"))
            effect = Pull(
                t.number("speed", minimum=0.1), "center" if toward == "center" else "caster"
            )
        case "orb_move" | "orb_attach" | "shield" | "zone":
            effect = _parse_support(kind, t)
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


def _parse_support(kind: str, t: Table) -> Effect:
    """Orb, shield and zone effects."""
    match kind:
        case "orb_move":
            return OrbMove(t.number("speed", minimum=0.1))
        case "orb_attach":
            return OrbAttach(t.number("speed", minimum=0.1), parse_effects(t.tables("effects")))
        case "shield":
            return Shield(t.number("amount", minimum=0), t.number("duration", minimum=0.01))
        case _:  # "zone"
            return Zone(
                radius=t.number("radius", minimum=0.1),
                duration=t.number("duration", minimum=0.01),
                at=_anchor(t),
                interval=t.number("interval", 0.25, minimum=0.05),
                visual=parse_visual(t),
                allies=parse_effects(t.tables("allies")),
                enemies=parse_effects(t.tables("enemies")),
            )


def _anchor(t: Table) -> Anchor:
    match t.string("at", "target", choices=ANCHORS):
        case "caster":
            return "caster"
        case "orb":
            return "orb"
        case _:
            return "target"


def parse_visual(t: Table) -> Visual:
    names = tuple(v.name.lower() for v in Visual)
    name = t.string("visual", "none", choices=names)
    try:
        return Visual[name.upper()]
    except KeyError:  # pragma: no cover - guarded by choices
        raise DataError(f"{t.where}: unknown visual {name!r}") from None
