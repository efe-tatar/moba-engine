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
import re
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
    PICKUP = 14
    """A power-up being taken."""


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
class Stun:
    """The target cannot move, attack or cast for a while."""

    duration: float


@dataclass(frozen=True, slots=True)
class Heal:
    """Gives back health, up to the maximum."""

    amount: float


@dataclass(frozen=True, slots=True)
class Restore:
    """Gives back some of a resource (mana, energy...), up to its maximum."""

    resource: str
    amount: float


@dataclass(frozen=True, slots=True)
class ResetAttack:
    """Makes the next basic attack available right away."""


# --- statuses -------------------------------------------------------------------------------

STATS = (
    "move_speed", "attack_damage", "attack_speed", "attack_range",
    "max_health", "health_regen", "damage_dealt", "damage_taken",
)  # fmt: skip
"""Stats a status can change. `attack_speed`, `damage_dealt` and `damage_taken` start at 1:
attacks come `attack_speed` times as often, and damage is multiplied by the other two."""

TRIGGERS = ("attack_hit", "ability_hit", "damaged", "kill", "cast")
"""When a status's trigger fires, for the unit holding it: its basic attack hits, its
ability damage hits, it takes damage, it kills, it casts an ability."""


@dataclass(frozen=True, slots=True)
class Modifier:
    """One change to a stat. A stat is worked out as
    (base + every flat) * (1 + every percent / 100) * every multiplier."""

    stat: str
    flat: float = 0.0
    percent: float = 0.0
    multiplier: float = 1.0


@dataclass(frozen=True, slots=True)
class Trigger:
    """Effects that run when something happens to the unit holding the status. They run as
    that unit, aimed at the other unit involved (the one hit, the attacker, the one killed;
    for `cast`, at the holder). Effects run by a trigger never fire triggers themselves."""

    when: str
    charges: int
    """How many times it can fire before the status ends (0 = no limit)."""
    effects: "tuple[Effect, ...]"
    on_self: bool = False
    """Aim the effects at the holder instead of the other unit (a heal on hit)."""


@dataclass(frozen=True, slots=True)
class StatusDef:
    """Something that stays on a unit for a while: stat changes, a shield, a trigger."""

    duration: float
    """Seconds (math.inf: until removed)."""
    id: str = ""
    """Statuses with the same id are the same status. Without an id, a status is the same as
    any other made by the same piece of data."""
    name: str = ""
    """Shown to its holder's player when set."""
    stacking: Literal["refresh", "stack"] = "refresh"
    """Applying it again: `refresh` restarts it (time, shield, charges); `stack` adds a copy."""
    modifiers: tuple[Modifier, ...] = ()
    shield: float = 0.0
    """Damage it soaks up before health does."""
    trigger: Trigger | None = None


@dataclass(frozen=True, slots=True)
class ApplyStatus:
    """Puts a status on the unit an effect is aimed at (else the caster)."""

    status: StatusDef


def speed_status(multiplier: float, duration: float) -> StatusDef:
    return StatusDef(duration, modifiers=(Modifier("move_speed", multiplier=multiplier),))


def shield_status(amount: float, duration: float) -> StatusDef:
    return StatusDef(duration, shield=amount)


type Effect = (
    Damage
    | DamageOverTime
    | Projectile
    | Area
    | Dash
    | Delay
    | Pull
    | Stun
    | OrbMove
    | OrbAttach
    | Zone
    | Heal
    | Restore
    | ResetAttack
    | ApplyStatus
)

EFFECT_TYPES = (
    "damage", "damage_over_time", "projectile", "area", "dash", "delay", "pull", "speed",
    "stun", "orb_move", "orb_attach", "shield", "zone", "heal", "restore", "reset_attack",
    "status",
)  # fmt: skip
ANCHORS = ("target", "caster", "orb")
"""Status effects (speed, stun, shield, status, heal...) apply to the unit an effect is aimed
at: the unit hit inside `on_hit` or `area` effects, otherwise the caster. `speed` and
`shield` are short ways to write the most common statuses."""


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
            effect = ApplyStatus(speed_status(multiplier, t.number("duration", minimum=0.01)))
        case "stun":
            effect = Stun(t.number("duration", minimum=0.01))
        case "heal" | "restore" | "reset_attack" | "status":
            effect = _parse_on_unit(kind, t)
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
            amount = t.number("amount", minimum=0)
            return ApplyStatus(shield_status(amount, t.number("duration", minimum=0.01)))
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


def _parse_on_unit(kind: str, t: Table) -> Effect:
    """Effects that change the unit they are aimed at: heals, resources, statuses."""
    match kind:
        case "heal":
            return Heal(t.number("amount", minimum=0))
        case "restore":
            return Restore(t.string("resource"), t.number("amount", minimum=0))
        case "reset_attack":
            return ResetAttack()
        case _:  # "status"
            return ApplyStatus(parse_status(t))


def parse_status(t: Table) -> StatusDef:
    """The keys of a `status` effect (also used by items and passives later)."""
    stacking = t.string("stacking", "refresh", choices=("refresh", "stack"))
    trigger_table = t.table("trigger")
    trigger = None
    if trigger_table is not None:
        trigger = Trigger(
            when=trigger_table.string("when", choices=TRIGGERS),
            charges=int(trigger_table.number("charges", 0, minimum=0)),
            effects=parse_effects(trigger_table.tables("effects")),
            on_self=trigger_table.string("on", "other", choices=("other", "self")) == "self",
        )
        trigger_table.done()
    modifiers: list[Modifier] = []
    mods = t.table("modifiers")
    if mods is not None:
        for stat in list(mods.raw):
            if stat not in STATS:
                raise mods.error(f"unknown stat {stat!r} (one of {', '.join(STATS)})")
            modifiers.append(_modifier(mods, stat))
        mods.done()
    return StatusDef(
        duration=t.number("duration", math.inf, minimum=0.01),
        id=t.string("id", ""),
        name=t.string("name", ""),
        stacking="stack" if stacking == "stack" else "refresh",
        modifiers=tuple(modifiers),
        shield=t.number("shield", 0, minimum=0),
        trigger=trigger,
    )


_CHANGE = re.compile(
    r"^\s*(?:(?P<x>[x*])\s*(?P<m>\d+(?:\.\d+)?)|(?P<f>[+-]?\d+(?:\.\d+)?)\s*(?P<pc>%?))\s*$"
)


def _modifier(mods: Table, stat: str) -> Modifier:
    """`"+40%"`, `"-30%"`: percent. `"x0.7"`: multiplier. `"+20"`, `-5`, `20`: flat."""
    raw: object = mods.raw[stat]
    if isinstance(raw, str):
        text = mods.string(stat)
    elif isinstance(raw, int | float) and not isinstance(raw, bool):
        text = str(mods.number(stat))
    else:
        text = ""
    match = _CHANGE.match(text)
    if match is None:
        raise mods.error(f'{stat!r} must be like "+20", "+40%", "-30%" or "x0.7"')
    if match["x"]:
        return Modifier(stat, multiplier=float(match["m"]))
    value = float(match["f"])
    return Modifier(stat, percent=value) if match["pc"] else Modifier(stat, flat=value)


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
