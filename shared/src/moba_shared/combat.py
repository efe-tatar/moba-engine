"""Combat rules: casting abilities, running effects, attacks, projectiles, damage.

These functions work on a Simulation; they live here to keep simulation.py readable.
"""

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from moba_shared.effects import (
    Area,
    Damage,
    DamageOverTime,
    Dash,
    Delay,
    Effect,
    EmpowerAttack,
    Projectile,
    Pull,
    SpeedChange,
    Stun,
    Visual,
)
from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.units import (
    AttackModifier,
    DamageOverTimeStatus,
    EventKind,
    LiveProjectile,
    SpeedStatus,
    Unit,
)

if TYPE_CHECKING:
    from moba_shared.simulation import Simulation

ATTACK_LEASH = 0.5
"""An attack winding up is cancelled if the target gets this much further than range."""
REPATH_INTERVAL = 0.25
PROJECTILE_STEP = 0.2
"""Projectiles move in steps of at most this many cells, so they cannot skip a unit."""
PULL_GAP = 0.15
"""Space left between a pulled unit and the one pulling it."""


@dataclass(frozen=True, slots=True)
class CastContext:
    caster: int
    team: int
    origin: Vec2
    target_point: Vec2
    direction: Vec2
    """Unit vector."""
    target: int | None = None
    """The unit an effect applies to (inside on_hit / area effects)."""


# --- Casting ------------------------------------------------------------------------------


def cast(sim: "Simulation", unit: Unit, slot_index: int, target: Vec2) -> bool:
    """Try to cast the ability in a slot. Returns False if it is not possible now."""
    if unit.dead or unit.dash_to is not None or unit.stunned(sim.time):
        return False
    if not 0 <= slot_index < len(unit.slots):
        return False
    slot = unit.slots[slot_index]
    ability = sim.data.abilities.get(slot.ability) if sim.data else None
    if ability is None or sim.time < slot.ready_at:
        return False
    pools = {res: unit.pool(res) for res in ability.cost}
    if any(p is None or p.value < ability.cost[res] for res, p in pools.items()):
        return False

    offset = target - unit.pos
    distance = offset.length()
    direction = offset * (1 / distance) if distance > 1e-6 else Vec2.from_angle(unit.facing)
    if ability.targeting == "self":
        point = unit.pos
    elif ability.targeting == "direction":
        point = unit.pos + direction * ability.range
    else:
        point = unit.pos + direction * min(distance, ability.range)

    for res, pool in pools.items():
        assert pool is not None
        pool.value -= ability.cost[res]
    slot.ready_at = sim.time + ability.cooldown
    unit.facing = direction.angle()
    ctx = CastContext(unit.id, unit.team, unit.pos, point, direction)
    run_effects(sim, ability.effects, ctx)
    return True


def run_effects(sim: "Simulation", effects: tuple[Effect, ...], ctx: CastContext) -> None:
    for effect in effects:
        run_effect(sim, effect, ctx)


def run_effect(sim: "Simulation", effect: Effect, ctx: CastContext) -> None:
    match effect:
        case Damage() | DamageOverTime():
            target = sim.living(ctx.target)  # never falls back to the caster
            if target is not None:
                _hurt(sim, target, effect, ctx.caster)
        case Projectile():
            sim.add_projectile(
                LiveProjectile(
                    id=sim.new_id(),
                    owner=ctx.caster,
                    team=ctx.team,
                    pos=ctx.origin,
                    direction=ctx.direction,
                    speed=effect.speed,
                    radius=effect.radius,
                    remaining=effect.range,
                    pierce=effect.pierce,
                    visual=effect.visual,
                    on_hit=effect.on_hit,
                )
            )
        case Area():
            _run_area(sim, effect, ctx)
        case Dash(speed=speed):
            caster = sim.living(ctx.caster)
            if caster is not None:
                caster.dash_to = ctx.target_point
                caster.dash_speed = speed
                caster.windup_until = None
        case Pull(speed=speed):
            _pull(sim, ctx, speed)
        case SpeedChange() | Stun() | EmpowerAttack():
            target = _status_target(sim, ctx)
            if target is not None and (
                target.structure is None or isinstance(effect, EmpowerAttack)
            ):
                _apply_status(sim, target, effect)
        case Delay():
            sim.schedule(sim.time + effect.seconds, effect.effects, ctx)
            if effect.warning_radius > 0:
                sim.emit(
                    EventKind.WARNING, Visual.NONE, ctx.target_point,
                    effect.warning_radius, 0.0, math.tau, effect.seconds,
                )  # fmt: skip


def _hurt(sim: "Simulation", target: Unit, effect: Damage | DamageOverTime, source: int) -> None:
    match effect:
        case Damage(amount=amount):
            damage(sim, target, amount, source)
        case DamageOverTime(amount=amount, duration=duration):
            status = DamageOverTimeStatus(amount / duration, sim.time + duration, source)
            target.dots.append(status)


def _apply_status(
    sim: "Simulation", target: Unit, effect: SpeedChange | Stun | EmpowerAttack
) -> None:
    match effect:
        case SpeedChange(multiplier=multiplier, duration=duration):
            target.speed_changes.append(SpeedStatus(multiplier, sim.time + duration))
        case Stun(duration=duration):
            target.stunned_until = max(target.stunned_until, sim.time + duration)
            target.windup_until = None
            if not target.forced:
                target.dash_to = None
        case EmpowerAttack():
            target.empowered = AttackModifier(sim.time + effect.duration, effect.effects)
            if effect.reset:
                target.attack_ready_at = min(target.attack_ready_at, sim.time)


def _status_target(sim: "Simulation", ctx: CastContext) -> Unit | None:
    """The unit an effect is aimed at, else the caster."""
    return sim.living(ctx.target if ctx.target is not None else ctx.caster)


def _pull(sim: "Simulation", ctx: CastContext, speed: float) -> None:
    target, caster = sim.living(ctx.target), sim.living(ctx.caster)
    if target is None or caster is None or target is caster or target.structure is not None:
        return  # structures cannot be moved
    offset = target.pos - caster.pos
    distance = offset.length()
    gap = caster.radius + target.radius + PULL_GAP
    if distance <= gap:
        return
    target.dash_to = caster.pos + offset * (gap / distance)
    target.dash_speed = speed
    target.forced = True
    target.path.clear()
    target.move_goal = None
    target.windup_until = None


def _run_area(sim: "Simulation", area: Area, ctx: CastContext) -> None:
    caster = sim.units.get(ctx.caster)
    if area.at == "caster":
        if caster is None or caster.dead:
            return
        center = caster.pos
    else:
        center = ctx.target_point
    direction = ctx.direction.angle()
    sim.emit(EventKind.BURST, area.visual, center, area.radius, direction, area.angle, 0.4)
    for unit in list(sim.units.values()):
        if unit.dead or unit.team == ctx.team:
            continue
        if _in_area(area, center, direction, unit):
            run_effects(sim, area.effects, replace(ctx, target=unit.id))


def _in_area(area: Area, center: Vec2, direction: float, unit: Unit) -> bool:
    offset = unit.pos - center
    distance = offset.length()
    if distance > area.radius + unit.radius:
        return False
    if area.shape == "circle" or distance < 1e-6:
        return True
    off_angle = abs((offset.angle() - direction + math.pi) % math.tau - math.pi)
    # Allow the unit's own width at the cone's edges.
    slack = math.asin(min(1.0, unit.radius / distance))
    return off_angle <= area.angle / 2 + slack


# --- Damage -------------------------------------------------------------------------------


def damage(sim: "Simulation", target: Unit, amount: float, source: int) -> None:
    if target.dead or amount <= 0:
        return
    if source != target.id:
        target.damaged_by[source] = sim.time
    target.health -= amount
    if target.health <= 0:
        kill(sim, target, source)


def kill(sim: "Simulation", unit: Unit, killer: int) -> None:
    unit.health = 0.0
    unit.dead = True
    unit.path.clear()
    unit.move_goal = None
    unit.attack_target = None
    unit.windup_until = None
    unit.dash_to = None
    unit.forced = False
    unit.dots.clear()
    unit.speed_changes.clear()
    unit.stunned_until = 0.0
    unit.empowered = None
    sim.deaths.append((unit.id, killer))


def update_statuses(sim: "Simulation", unit: Unit) -> None:
    dt = sim.dt
    unit.health = min(unit.max_health, unit.health + unit.health_regen * dt)
    for pool in unit.pools:
        pool.value = min(pool.max, max(0.0, pool.value + pool.regen * dt))
    for dot in list(unit.dots):
        damage(sim, unit, dot.per_second * dt, dot.source)
        if unit.dead:
            return
    unit.dots = [d for d in unit.dots if d.until > sim.time]
    unit.speed_changes = [s for s in unit.speed_changes if s.until > sim.time]
    if unit.empowered is not None and unit.empowered.until <= sim.time:
        unit.empowered = None


# --- Basic attacks ------------------------------------------------------------------------


def update_attack(sim: "Simulation", unit: Unit) -> None:
    """Chase and hit the attack target. Sets unit.path when it needs to walk."""
    if unit.attack_target is None or unit.attack is None:
        return
    target = sim.living(unit.attack_target)
    if target is None or target.team == unit.team:
        unit.attack_target = None
        unit.windup_until = None
        return
    attack = unit.attack
    reach = attack.range + target.radius
    distance = unit.pos.distance_to(target.pos)

    if unit.windup_until is not None:
        if distance > reach + ATTACK_LEASH:
            unit.windup_until = None  # target got away: cancel
        elif sim.time >= unit.windup_until:
            unit.windup_until = None
            _release_attack(sim, unit, target)
        return

    if distance > reach:
        if sim.time >= unit.repath_at or not unit.path:
            unit.path = sim.path_for(unit, target.pos)
            unit.repath_at = sim.time + REPATH_INTERVAL
        return

    unit.path.clear()
    unit.facing = (target.pos - unit.pos).angle()
    if sim.time >= unit.attack_ready_at:
        unit.attack_ready_at = sim.time + attack.interval
        unit.windup_until = sim.time + attack.windup
        if attack.windup <= 0:
            unit.windup_until = None
            _release_attack(sim, unit, target)


def _release_attack(sim: "Simulation", unit: Unit, target: Unit) -> None:
    attack = unit.attack
    assert attack is not None
    extra: tuple[Effect, ...] = ()
    if unit.empowered is not None:
        extra = unit.empowered.effects
        unit.empowered = None
    if attack.projectile_speed is None:
        damage(sim, target, attack.damage, unit.id)
        ctx = CastContext(unit.id, unit.team, unit.pos, target.pos, Vec2.from_angle(unit.facing))
        run_effects(sim, extra, replace(ctx, target=target.id))
        return
    sim.add_projectile(
        LiveProjectile(
            id=sim.new_id(),
            owner=unit.id,
            team=unit.team,
            pos=unit.pos,
            direction=Vec2.from_angle(unit.facing),
            speed=attack.projectile_speed,
            radius=0.15,
            remaining=math.inf,
            pierce=False,
            visual=attack.visual,
            on_hit=(Damage(attack.damage), *extra),
            homing_target=target.id,
        )
    )


# --- Movement extras ----------------------------------------------------------------------


def update_dash(sim: "Simulation", unit: Unit) -> bool:
    """Move a dashing unit. Returns True while the dash goes on."""
    if unit.dash_to is None:
        return False
    budget = unit.dash_speed * sim.dt
    while budget > 1e-9:
        offset = unit.dash_to - unit.pos
        distance = offset.length()
        if distance < 1e-6:
            break
        step = min(budget, PROJECTILE_STEP, distance)
        nxt = unit.pos + offset * (step / distance)
        if not sim.map.grid.circle_clear(nxt, unit.radius):
            break  # hit a wall or the edge of the void
        unit.pos = nxt
        unit.facing = offset.angle()
        budget -= step
    else:
        return True
    unit.dash_to = None
    unit.forced = False
    if unit.move_goal is not None:
        unit.path = sim.path_for(unit, unit.move_goal)
    return False


# --- Projectiles --------------------------------------------------------------------------


def update_projectile(sim: "Simulation", p: LiveProjectile) -> bool:
    """Move a projectile and apply its hits. Returns False when it is gone."""
    budget = p.speed * sim.dt
    while budget > 1e-9:
        step = min(budget, PROJECTILE_STEP)
        budget -= step
        if p.homing_target is not None:
            target = sim.living(p.homing_target)
            if target is None:
                return False
            offset = target.pos - p.pos
            distance = offset.length()
            if distance <= step + target.radius:
                _hit(sim, p, target)
                return False
            p.direction = offset * (1 / distance)
            p.pos = p.pos + p.direction * step
            continue

        p.pos = p.pos + p.direction * step
        p.remaining -= step
        for unit in list(sim.units.values()):
            if unit.dead or unit.team == p.team or unit.id in p.hit:
                continue
            if unit.pos.distance_to(p.pos) <= unit.radius + p.radius:
                _hit(sim, p, unit)
                if not p.pierce:
                    return False
        cx, cy = math.floor(p.pos.x), math.floor(p.pos.y)
        if p.remaining <= 0 or sim.map.grid.cell(cx, cy) is Cell.WALL:
            return False  # out of range, hit a wall or left the map (void does not stop it)
    return True


def _hit(sim: "Simulation", p: LiveProjectile, target: Unit) -> None:
    p.hit.add(target.id)
    ctx = CastContext(p.owner, p.team, p.pos, p.pos, p.direction, target=target.id)
    run_effects(sim, p.on_hit, ctx)
