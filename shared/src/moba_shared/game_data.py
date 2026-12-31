"""Heroes, abilities and resources, loaded from the data/ folder.

    data/resources/<id>.toml   resource types (mana, energy, ...): name and colour
    data/abilities/<id>.toml   abilities: cooldown, cost, targeting, effects
    data/heroes/<id>.toml      heroes: stats, basic attack, resources, ability slots
    data/structures/<id>.toml  structures (turrets...): stats and basic attack
    data/dummies/<id>.toml     training dummies: stats (they cannot die)
    data/minions/<id>.toml     minions (lane soldiers): stats, sight and basic attack

The id of each thing is its file name. Server and client must load identical data:
`content_hash` covers every file in data/ and is checked when connecting.
"""

import hashlib
import re
import tomllib
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Literal

from moba_shared.data_reader import DataError, Table
from moba_shared.effects import Effect, Restore, StatusDef, Visual, parse_effects, parse_visual

_ID = re.compile(r"[a-z0-9_]{1,64}")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


@dataclass(frozen=True, slots=True)
class ResourceDef:
    id: str
    name: str
    color: str
    """Bar colour, like "#3a7bd5"."""


@dataclass(frozen=True, slots=True)
class PoolDef:
    """A resource as a particular hero has it."""

    resource: str
    max: float
    regen: float
    """Per second; negative values make it decay."""
    start: float


@dataclass(frozen=True, slots=True)
class AttackDef:
    range: float
    damage: float
    interval: float
    """Seconds between attacks."""
    windup: float
    """Seconds between starting an attack and the hit (or the projectile leaving)."""
    projectile_speed: float | None
    """None: melee, the hit is instant."""
    visual: Visual


@dataclass(frozen=True, slots=True)
class AbilityDef:
    id: str
    name: str
    description: str
    """Shown in the ability's tooltip."""
    cooldown: float
    cost: dict[str, float]
    targeting: Literal["direction", "point", "self"]
    range: float
    effects: tuple[Effect, ...]


@dataclass(frozen=True, slots=True)
class OrbDef:
    """A hero with an `[orb]` section has an orb (see units.Orb)."""

    leash: float
    return_speed: float


@dataclass(frozen=True, slots=True)
class HeroDef:
    id: str
    name: str
    health: float
    health_regen: float
    move_speed: float
    radius: float
    attack: AttackDef
    pools: tuple[PoolDef, ...]
    abilities: tuple[str, ...]
    """Ability ids for the slots at spawn (slot 0 = first ability key)."""
    orb: OrbDef | None = None


@dataclass(frozen=True, slots=True)
class StructureDef:
    """Something built into the map that never moves: turrets..."""

    id: str
    name: str
    health: float
    radius: float
    """Collision radius in cells; the map's obstacle cells give it its footprint."""
    attack: AttackDef | None
    """None: it does not shoot."""


@dataclass(frozen=True, slots=True)
class DummyDef:
    """A training dummy: it never moves on its own and cannot die, but it can be hit, slowed,
    stunned and dragged around like a hero."""

    id: str
    name: str
    health: float
    radius: float
    reset_after: float
    """Seconds left alone (not hurt, stunned, slowed or moved) before it heals up and goes
    back to its spot."""


@dataclass(frozen=True, slots=True)
class PowerupDef:
    """Something lying on the map that a hero takes by walking over it."""

    id: str
    name: str
    color: str
    """How the client draws it, like "#6fd3ff"."""
    radius: float
    """A hero this close (plus its own radius) takes it."""
    respawn: float
    """Seconds before it comes back once taken."""
    first_spawn: float
    """Seconds after the start before it first appears."""
    effects: tuple[Effect, ...]
    """Run on the hero who takes it, as if that hero cast them on itself."""


@dataclass(frozen=True, slots=True)
class MinionDef:
    """A lane soldier: it walks its lane and fights whatever it meets on the way."""

    id: str
    name: str
    health: float
    radius: float
    move_speed: float
    sight: float
    """Enemies this close (in cells) draw it off its lane."""
    leash: float
    """It gives up on a target that gets this far away, and goes back to its lane."""
    attack: AttackDef


@dataclass(frozen=True, slots=True)
class GameData:
    resources: dict[str, ResourceDef]
    abilities: dict[str, AbilityDef]
    heroes: dict[str, HeroDef]
    content_hash: str
    structures: dict[str, StructureDef] = field(default_factory=dict[str, StructureDef])
    dummies: dict[str, DummyDef] = field(default_factory=dict[str, DummyDef])
    minions: dict[str, MinionDef] = field(default_factory=dict[str, MinionDef])
    powerups: dict[str, PowerupDef] = field(default_factory=dict[str, PowerupDef])
    # Stable numbering, used to refer to things in network messages.
    resource_ids: tuple[str, ...] = field(init=False)
    ability_ids: tuple[str, ...] = field(init=False)
    hero_ids: tuple[str, ...] = field(init=False)
    unit_kinds: tuple[str, ...] = field(init=False)
    """Every hero id, then every structure, dummy and minion id: what a unit can be."""
    powerup_ids: tuple[str, ...] = field(init=False)
    status_names: tuple[str, ...] = field(init=False)
    """Every named status in abilities and power-ups (shown to the player who has it)."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "resource_ids", tuple(sorted(self.resources)))
        object.__setattr__(self, "ability_ids", tuple(sorted(self.abilities)))
        object.__setattr__(self, "hero_ids", tuple(sorted(self.heroes)))
        kinds = (
            *self.hero_ids,
            *sorted(self.structures),
            *sorted(self.dummies),
            *sorted(self.minions),
        )
        object.__setattr__(self, "unit_kinds", kinds)
        object.__setattr__(self, "powerup_ids", tuple(sorted(self.powerups)))
        everything = [e for a in self.abilities.values() for e in a.effects]
        everything += [e for p in self.powerups.values() for e in p.effects]
        names = {s.name for s in _inner(everything, StatusDef) if s.name}
        object.__setattr__(self, "status_names", tuple(sorted(names)))


def _inner[T](effects: list[Effect], kind: type[T]) -> list[T]:
    """Everything of a kind in effect trees, nested ones included."""
    out: list[T] = []
    todo: list[object] = list(effects)
    while todo:
        thing = todo.pop()
        if isinstance(thing, kind):
            out.append(thing)
        if is_dataclass(thing) and not isinstance(thing, type):
            for f in fields(thing):
                value: object = getattr(thing, f.name)
                if isinstance(value, tuple):
                    todo.extend(value)  # pyright: ignore[reportUnknownArgumentType]
                elif is_dataclass(value):
                    todo.append(value)
    return out


def load_game_data(data_dir: Path) -> GameData:
    resources = {i: _resource(i, t) for i, t in _tables(data_dir / "resources")}
    abilities = {i: _ability(i, t) for i, t in _tables(data_dir / "abilities")}
    heroes = {i: _hero(i, t) for i, t in _tables(data_dir / "heroes")}
    structures = {i: _structure(i, t) for i, t in _tables(data_dir / "structures")}
    dummies = {i: _dummy(i, t) for i, t in _tables(data_dir / "dummies")}
    minions = {i: _minion(i, t) for i, t in _tables(data_dir / "minions")}
    powerups = {i: _powerup(i, t) for i, t in _tables(data_dir / "powerups")}
    seen: set[str] = set()
    for ids in (heroes, structures, dummies, minions):
        for thing in ids:
            if thing in seen:
                raise DataError(f"{thing!r} names two things (heroes, structures...): rename one")
            seen.add(thing)
    for ability in abilities.values():
        for res in ability.cost:
            if res not in resources:
                raise DataError(f"ability {ability.id!r} costs unknown resource {res!r}")
    _check_restores(resources, abilities, powerups)
    for hero in heroes.values():
        for pool in hero.pools:
            if pool.resource not in resources:
                raise DataError(f"hero {hero.id!r} has unknown resource {pool.resource!r}")
        for ability_id in hero.abilities:
            if ability_id not in abilities:
                raise DataError(f"hero {hero.id!r} has unknown ability {ability_id!r}")
    return GameData(
        resources, abilities, heroes, data_hash(data_dir), structures, dummies, minions, powerups
    )


def _check_restores(
    resources: dict[str, ResourceDef],
    abilities: dict[str, AbilityDef],
    powerups: dict[str, PowerupDef],
) -> None:
    effect_lists = [(f"ability {a.id!r}", list(a.effects)) for a in abilities.values()]
    effect_lists += [(f"power-up {p.id!r}", list(p.effects)) for p in powerups.values()]
    for owner, effects in effect_lists:
        for restore in _inner(effects, Restore):
            if restore.resource not in resources:
                raise DataError(f"{owner} restores unknown resource {restore.resource!r}")


def data_hash(data_dir: Path) -> str:
    """Hash of every data file (names and contents, whatever the line endings)."""
    h = hashlib.sha256()
    for path in sorted(data_dir.rglob("*.toml")):
        h.update(path.relative_to(data_dir).as_posix().encode() + b"\0")
        h.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()[:16]


def _tables(folder: Path) -> list[tuple[str, Table]]:
    out: list[tuple[str, Table]] = []
    for path in sorted(folder.glob("*.toml")):
        if not _ID.fullmatch(path.stem):
            raise DataError(f"{path}: file names must be lowercase letters, digits and _")
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise DataError(f"{path}: invalid TOML: {e}") from e
        out.append((path.stem, Table(raw, f"{folder.name}/{path.name}")))
    return out


def _resource(rid: str, t: Table) -> ResourceDef:
    color = t.string("color")
    if not _COLOR.fullmatch(color):
        raise t.error("'color' must look like \"#3a7bd5\"")
    r = ResourceDef(rid, t.string("name"), color)
    t.done()
    return r


def _ability(aid: str, t: Table) -> AbilityDef:
    targeting = t.string("targeting", choices=("direction", "point", "self"))
    a = AbilityDef(
        id=aid,
        name=t.string("name"),
        description=t.string("description", ""),
        cooldown=t.number("cooldown", minimum=0),
        cost=t.numbers_table("cost"),
        targeting=_targeting(targeting),
        range=t.number("range", 0, minimum=0),
        effects=parse_effects(t.tables("effects")),
    )
    t.done()
    return a


def _attack(attack: Table) -> AttackDef:
    projectile_speed = attack.number("projectile_speed", 0, minimum=0)
    attack_def = AttackDef(
        range=attack.number("range", minimum=0.1),
        damage=attack.number("damage", minimum=0),
        interval=attack.number("interval", minimum=0.05),
        windup=attack.number("windup", 0, minimum=0),
        projectile_speed=projectile_speed or None,
        visual=parse_visual(attack),
    )
    attack.done()
    return attack_def


def _structure(sid: str, t: Table) -> StructureDef:
    stats = _required(t, "stats")
    attack = t.table("attack")
    structure = StructureDef(
        id=sid,
        name=t.string("name"),
        health=stats.number("health", minimum=1),
        radius=stats.number("radius", minimum=0.1),
        attack=_attack(attack) if attack is not None else None,
    )
    stats.done()
    t.done()
    return structure


def _dummy(did: str, t: Table) -> DummyDef:
    stats = _required(t, "stats")
    dummy = DummyDef(
        id=did,
        name=t.string("name"),
        health=stats.number("health", minimum=1),
        radius=stats.number("radius", minimum=0.1),
        reset_after=stats.number("reset_after", minimum=0),
    )
    stats.done()
    t.done()
    return dummy


def _minion(mid: str, t: Table) -> MinionDef:
    stats = _required(t, "stats")
    minion = MinionDef(
        id=mid,
        name=t.string("name"),
        health=stats.number("health", minimum=1),
        radius=stats.number("radius", minimum=0.1),
        move_speed=stats.number("move_speed", minimum=0.1),
        sight=stats.number("sight", minimum=0.5),
        leash=stats.number("leash", minimum=0.5),
        attack=_attack(_required(t, "attack")),
    )
    stats.done()
    t.done()
    return minion


def _powerup(pid: str, t: Table) -> PowerupDef:
    color = t.string("color")
    if not _COLOR.fullmatch(color):
        raise t.error("'color' must look like \"#6fd3ff\"")
    powerup = PowerupDef(
        id=pid,
        name=t.string("name"),
        color=color,
        radius=t.number("radius", 0.6, minimum=0.1),
        respawn=t.number("respawn", minimum=1),
        first_spawn=t.number("first_spawn", 0, minimum=0),
        effects=parse_effects(t.tables("effects")),
    )
    t.done()
    return powerup


def _hero(hid: str, t: Table) -> HeroDef:
    stats = _required(t, "stats")
    attack_def = _attack(_required(t, "attack"))
    pools: list[PoolDef] = []
    resources = t.table("resources")
    if resources is not None:
        for rid in list(resources.raw):
            p = resources.table(rid)
            assert p is not None
            maximum = p.number("max", minimum=0)
            pools.append(PoolDef(rid, maximum, p.number("regen", 0), p.number("start", maximum)))
            p.done()
        resources.done()
    hero = HeroDef(
        id=hid,
        name=t.string("name"),
        health=stats.number("health", minimum=1),
        health_regen=stats.number("health_regen", 0),
        move_speed=stats.number("move_speed", minimum=0.1),
        radius=stats.number("radius", 0.4, minimum=0.1),
        attack=attack_def,
        pools=tuple(pools),
        abilities=tuple(t.strings("abilities")),
        orb=_orb(t.table("orb")),
    )
    if hero.radius >= 0.5:
        raise stats.error("'radius' must be below 0.5 to fit through 1-cell corridors")
    stats.done()
    t.done()
    return hero


def _orb(t: Table | None) -> OrbDef | None:
    if t is None:
        return None
    orb = OrbDef(t.number("leash", 12, minimum=1), t.number("return_speed", 14, minimum=0.1))
    t.done()
    return orb


def _required(t: Table, key: str) -> Table:
    sub = t.table(key)
    if sub is None:
        raise t.error(f"missing [{key}] section")
    return sub


def _targeting(name: str) -> Literal["direction", "point", "self"]:
    match name:
        case "direction":
            return "direction"
        case "point":
            return "point"
        case _:
            return "self"
