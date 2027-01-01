"""Combat rules: casting abilities, running effects, attacks, projectiles, damage.

These functions work on a Simulation; they live here to keep simulation.py readable.
"""

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

from moba_shared.effects import (
    ApplyStatus,
    Area,
    Damage,
    DamageOverTime,
    Dash,
    Delay,
    Effect,
    Heal,
    OrbAttach,
    OrbMove,
    Projectile,
    Pull,
    ResetAttack,
    Restore,
    StatusDef,
    Stun,
    Visual,
    Zone,
)
from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.units import (
    Action,
    DamageOverTimeStatus,
    EventKind,
    LiveProjectile,
    LiveZone,
    Orb,
    Status,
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
ALLY_PICK_RADIUS = 1.5
"""orb_attach picks the ally this close to the target point (else the caster)."""
ORB_CATCH = 0.1
"""An orb flying to a unit sticks to it once this close."""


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
    center: Vec2 | None = None
    """Centre of the area or zone an effect runs in (for pulls to the centre)."""
    triggered: bool = False
    """Run by a trigger: nothing it does fires triggers (no chains of procs)."""


type Via = Literal["ability", "attack", "dot", "trigger"]
"""What a hit came from: decides which triggers it fires."""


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
    unit.act(Action.CAST)
    ctx = CastContext(unit.id, unit.team, unit.pos, point, direction)
    run_effects(sim, ability.effects, ctx)
    fire_triggers(sim, unit, "cast", None)
    return True


def run_effects(sim: "Simulation", effects: tuple[Effect, ...], ctx: CastContext) -> None:
    for effect in effects:
        run_effect(sim, effect, ctx)


def run_effect(sim: "Simulation", effect: Effect, ctx: CastContext) -> None:
    match effect:
        case Damage() | DamageOverTime():
            target = sim.living(ctx.target)  # never falls back to the caster
            if target is not None:
                _hurt(sim, target, effect, ctx.caster, "trigger" if ctx.triggered else "ability")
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
                    triggered=ctx.triggered,
                )
            )
        case Area():
            _run_area(sim, effect, ctx)
        case Dash() | Pull():
            _run_movement(sim, effect, ctx)
        case Stun() | ApplyStatus() | Heal() | Restore() | ResetAttack():
            target = _status_target(sim, ctx)
            if target is None:
                return
            hostile = isinstance(effect, Stun | ApplyStatus) and target.team != ctx.team
            if target.structure is None or not hostile:  # structures shrug off enemies
                _apply_status(sim, target, effect, ctx.caster)
        case OrbMove() | OrbAttach() | Zone():
            _run_orb_or_zone(sim, effect, ctx)
        case Delay():
            sim.schedule(sim.time + effect.seconds, effect.effects, ctx)
            if effect.warning_radius > 0:
                sim.emit(
                    EventKind.WARNING, Visual.NONE, ctx.target_point,
                    effect.warning_radius, 0.0, math.tau, effect.seconds,
                )  # fmt: skip


def _run_movement(sim: "Simulation", effect: Dash | Pull, ctx: CastContext) -> None:
    match effect:
        case Dash(speed=speed):
            caster = sim.living(ctx.caster)
            if caster is not None:
                caster.dash_to = ctx.target_point
                caster.dash_speed = speed
                caster.windup_until = None
        case Pull():
            _pull(sim, ctx, effect)


def _run_orb_or_zone(
    sim: "Simulation", effect: OrbMove | OrbAttach | Zone, ctx: CastContext
) -> None:
    match effect:
        case OrbMove(speed=speed):
            orb = _orb_of(sim, ctx.caster)
            if orb is not None:
                orb.attached = orb.follow = None
                orb.flying_to = ctx.target_point
                orb.speed = speed
        case OrbAttach():
            _orb_attach(sim, effect, ctx)
        case Zone():
            _start_zone(sim, effect, ctx)


def _hurt(
    sim: "Simulation", target: Unit, effect: Damage | DamageOverTime, source: int, via: Via
) -> None:
    match effect:
        case Damage(amount=amount):
            damage(sim, target, amount, source, via)
        case DamageOverTime(amount=amount, duration=duration):
            status = DamageOverTimeStatus(amount / duration, sim.time + duration, source)
            target.dots.append(status)


def _apply_status(
    sim: "Simulation",
    target: Unit,
    effect: Stun | ApplyStatus | Heal | Restore | ResetAttack,
    source: int,
) -> None:
    match effect:
        case Stun(duration=duration):
            target.stunned_until = max(target.stunned_until, sim.time + duration)
            target.windup_until = None
            if not target.forced:
                target.dash_to = None
        case ApplyStatus(status=definition):
            add_status(sim, target, definition, source)
        case Heal(amount=amount):
            target.health = min(target.max_health, target.health + amount)
        case Restore(resource=resource, amount=amount):
            pool = target.pool(resource)
            if pool is not None:
                pool.value = min(pool.max, pool.value + amount)
        case ResetAttack():
            target.attack_ready_at = min(target.attack_ready_at, sim.time)


def add_status(sim: "Simulation", unit: Unit, definition: StatusDef, source: int) -> Status:
    """Put a status on a unit. The same status again restarts it, unless it stacks."""
    key: object = definition.id or definition
    charges = definition.trigger.charges if definition.trigger is not None else 0
    until = sim.time + definition.duration
    if definition.stacking == "refresh":
        for status in unit.statuses:
            if status.key == key:
                status.source, status.started, status.until = source, sim.time, until
                status.shield, status.charges = definition.shield, charges
                return status
    status = Status(definition, key, source, sim.time, until, definition.shield, charges)
    unit.statuses.append(status)
    update_max_health(unit)
    return status


def update_max_health(unit: Unit) -> None:
    """Follow max health changes from statuses: a raise adds health, a drop only caps it."""
    new = unit.stat("max_health", unit.base_max_health)
    if new > unit.max_health:
        unit.health += new - unit.max_health
    unit.max_health = new
    unit.health = min(unit.health, unit.max_health)


def fire_triggers(sim: "Simulation", holder: Unit | None, when: str, other: Unit | None) -> None:
    """Run the triggers of `holder`'s statuses that wait for `when`, aimed at `other`."""
    if holder is None or holder.dead:
        return
    for status in list(holder.statuses):
        trigger = status.definition.trigger
        if trigger is None or trigger.when != when or status not in holder.statuses:
            continue
        if trigger.charges:
            status.charges -= 1
            if status.charges <= 0:
                holder.statuses.remove(status)
                update_max_health(holder)
        aim = holder if trigger.on_self or other is None else other
        ctx = CastContext(
            holder.id, holder.team, holder.pos, aim.pos, Vec2.from_angle(holder.facing),
            target=aim.id, triggered=True,
        )  # fmt: skip
        run_effects(sim, trigger.effects, ctx)


def _status_target(sim: "Simulation", ctx: CastContext) -> Unit | None:
    """The unit an effect is aimed at, else the caster."""
    return sim.living(ctx.target if ctx.target is not None else ctx.caster)


def _pull(sim: "Simulation", ctx: CastContext, pull: Pull) -> None:
    target, caster = sim.living(ctx.target), sim.living(ctx.caster)
    if target is None or caster is None or target is caster or target.structure is not None:
        return  # structures cannot be moved
    if pull.toward == "center":
        if ctx.center is None or target.pos.distance_to(ctx.center) < 1e-3:
            return
        destination = ctx.center
    else:
        offset = target.pos - caster.pos
        distance = offset.length()
        gap = caster.radius + target.radius + PULL_GAP
        if distance <= gap:
            return
        destination = caster.pos + offset * (gap / distance)
    target.dash_to = destination
    target.dash_speed = pull.speed
    target.forced = True
    target.path.clear()
    target.move_goal = None
    target.windup_until = None


def _anchor_point(sim: "Simulation", at: str, ctx: CastContext) -> Vec2 | None:
    """Where an area or zone goes: the target point, the caster or the caster's orb."""
    if at == "target":
        return ctx.target_point
    caster = sim.living(ctx.caster)
    if caster is None:
        return None
    if at == "orb":
        return caster.orb.pos if caster.orb is not None else None
    return caster.pos


def _run_area(sim: "Simulation", area: Area, ctx: CastContext) -> None:
    center = _anchor_point(sim, area.at, ctx)
    if center is None:
        return
    direction = ctx.direction.angle()
    sim.emit(EventKind.BURST, area.visual, center, area.radius, direction, area.angle, 0.4)
    for unit in list(sim.units.values()):
        if unit.dead or unit.team == ctx.team:
            continue
        if _in_area(area, center, direction, unit):
            run_effects(sim, area.effects, replace(ctx, target=unit.id, center=center))


# --- Zones --------------------------------------------------------------------------------


def _start_zone(sim: "Simulation", zone: Zone, ctx: CastContext) -> None:
    center = _anchor_point(sim, zone.at, ctx)
    if center is None:
        return
    live = LiveZone(
        team=ctx.team,
        caster=ctx.caster,
        center=center,
        radius=zone.radius,
        until=sim.time + zone.duration,
        next_at=sim.time,
        interval=zone.interval,
        allies=zone.allies,
        enemies=zone.enemies,
        triggered=ctx.triggered,
    )
    sim.zones.append(live)
    sim.emit(EventKind.BURST, zone.visual, center, zone.radius, 0.0, math.tau, zone.duration)


def update_zone(sim: "Simulation", zone: LiveZone) -> bool:
    """Run a zone's effects when due. Returns False once it is over."""
    if sim.time >= zone.until:
        return False
    if sim.time < zone.next_at:
        return True
    zone.next_at += zone.interval
    ctx = CastContext(
        zone.caster, zone.team, zone.center, zone.center, Vec2(1.0, 0.0),
        center=zone.center, triggered=zone.triggered,
    )  # fmt: skip
    for unit in list(sim.units.values()):
        if unit.dead or unit.pos.distance_to(zone.center) > zone.radius + unit.radius:
            continue
        effects = zone.allies if unit.team == zone.team else zone.enemies
        run_effects(sim, effects, replace(ctx, target=unit.id))
    return True


# --- Orbs ---------------------------------------------------------------------------------


def _orb_of(sim: "Simulation", unit_id: int) -> Orb | None:
    caster = sim.living(unit_id)
    return caster.orb if caster is not None else None


def _orb_attach(sim: "Simulation", effect: OrbAttach, ctx: CastContext) -> None:
    caster = sim.living(ctx.caster)
    if caster is None or caster.orb is None:
        return
    allies = [
        u for u in sim.units.values()
        if not u.dead and u.team == caster.team and u.structure is None
        and u.pos.distance_to(ctx.target_point) <= ALLY_PICK_RADIUS + u.radius
    ]  # fmt: skip
    ally = min(allies, key=lambda u: (u.pos.distance_to(ctx.target_point), u.id), default=caster)
    orb = caster.orb
    orb.flying_to = None
    orb.attached = None
    orb.follow = ally.id
    orb.speed = effect.speed
    run_effects(sim, effect.effects, replace(ctx, target=ally.id))


def update_orb(sim: "Simulation", owner: Unit) -> None:
    """Move an orb along: stick to its unit, fly on, or come back when left too far behind."""
    orb = owner.orb
    if orb is None:
        return
    if orb.attached is not None:
        holder = sim.living(orb.attached)
        if holder is not None and (
            holder is owner or holder.pos.distance_to(owner.pos) <= orb.leash
        ):
            orb.pos = holder.pos
            return
        _send_home(orb, owner)  # the ally died or wandered off: come back
    if orb.follow is not None:
        target = sim.living(orb.follow)
        if target is None or (
            target is not owner and target.pos.distance_to(owner.pos) > orb.leash
        ):
            _send_home(orb, owner)
            target = owner
        if _fly(orb, target.pos, orb.speed * sim.dt):
            orb.attached, orb.follow = target.id, None
        return
    if orb.flying_to is not None:
        if _fly(orb, orb.flying_to, orb.speed * sim.dt):
            orb.flying_to = None
        return
    if orb.pos.distance_to(owner.pos) > orb.leash:  # resting, but she walked away
        _send_home(orb, owner)


def _send_home(orb: Orb, owner: Unit) -> None:
    orb.attached = orb.flying_to = None
    orb.follow = owner.id
    orb.speed = orb.return_speed


def _fly(orb: Orb, goal: Vec2, step: float) -> bool:
    """Move towards a point; True on arrival. Orbs float, so walls do not stop them."""
    offset = goal - orb.pos
    distance = offset.length()
    if distance <= max(step, ORB_CATCH):
        orb.pos = goal
        return True
    orb.pos = orb.pos + offset * (step / distance)
    return False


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


def damage(
    sim: "Simulation", target: Unit, amount: float, source: int, via: Via = "ability"
) -> None:
    """Every hit goes through here: the attacker's and the target's modifiers, shields,
    health, death, then the triggers it fires (none for hits made by triggers)."""
    if target.dead or amount <= 0:
        return
    attacker = sim.units.get(source) if source != target.id else None
    if attacker is not None:
        amount *= attacker.stat("damage_dealt")
    amount *= target.stat("damage_taken")
    if amount <= 0:
        return
    if source != target.id:
        target.damaged_by[source] = sim.time
    for status in target.statuses:  # shields soak up damage first, oldest first
        soaked = min(status.shield, amount)
        status.shield -= soaked
        amount -= soaked
    target.statuses = [s for s in target.statuses if not _used_up(s)]
    target.health -= amount
    target.disturbed_at = sim.time
    killed = False
    if target.health <= 0:
        if target.dummy is not None:
            target.health = 1.0  # a dummy goes down to its last point, never out
        else:
            kill(sim, target, source)
            killed = True
    if via != "trigger":
        _hit_triggers(sim, target, attacker, via, killed)


def _hit_triggers(
    sim: "Simulation", target: Unit, attacker: Unit | None, via: Via, killed: bool
) -> None:
    fire_triggers(sim, target, "damaged", attacker)
    if attacker is None or attacker.team == target.team:
        return
    if via == "attack":
        fire_triggers(sim, attacker, "attack_hit", target)
    elif via == "ability":
        fire_triggers(sim, attacker, "ability_hit", target)
    if killed:
        fire_triggers(sim, attacker, "kill", target)


def _used_up(status: Status) -> bool:
    """A status that was only a shield ends when the shield is gone."""
    d = status.definition
    return d.shield > 0 and status.shield <= 0 and not d.modifiers and d.trigger is None


def kill(sim: "Simulation", unit: Unit, killer: int) -> None:
    unit.health = 0.0
    unit.dead = True
    unit.died_at = sim.time
    unit.path.clear()
    unit.move_goal = None
    unit.attack_target = None
    unit.attack_move = None
    unit.windup_until = None
    unit.dash_to = None
    unit.forced = False
    unit.dots.clear()
    unit.statuses.clear()
    unit.max_health = unit.base_max_health
    unit.stunned_until = 0.0
    sim.deaths.append((unit.id, killer))


def update_statuses(sim: "Simulation", unit: Unit) -> None:
    dt = sim.dt
    regen = unit.stat("health_regen", unit.health_regen)
    unit.health = min(unit.max_health, unit.health + regen * dt)
    for pool in unit.pools:
        pool.value = min(pool.max, max(0.0, pool.value + pool.regen * dt))
    for dot in list(unit.dots):
        damage(sim, unit, dot.per_second * dt, dot.source, "dot")
        if unit.dead:
            return
    unit.dots = [d for d in unit.dots if d.until > sim.time]
    if any(s.until <= sim.time for s in unit.statuses):
        unit.statuses = [s for s in unit.statuses if s.until > sim.time]
        update_max_health(unit)
    if unit.dummy is not None:
        _reset_dummy(sim, unit)


def _reset_dummy(sim: "Simulation", unit: Unit) -> None:
    """A dummy left alone for a while heals up and goes back to its spot."""
    busy = unit.dash_to is not None or unit.stunned(sim.time) or unit.dots or unit.statuses
    if busy:
        unit.disturbed_at = sim.time
        return
    dummy = sim.data.dummies.get(unit.dummy or "") if sim.data is not None else None
    if dummy is None or sim.time - unit.disturbed_at < dummy.reset_after:
        return
    unit.health = unit.max_health
    if unit.home is not None:
        unit.pos = unit.home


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
    reach = unit.stat("attack_range", attack.range) + target.radius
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
        unit.attack_ready_at = sim.time + attack.interval / max(0.1, unit.stat("attack_speed"))
        unit.windup_until = sim.time + attack.windup
        unit.act(Action.ATTACK)
        if attack.windup <= 0:
            unit.windup_until = None
            _release_attack(sim, unit, target)


def _release_attack(sim: "Simulation", unit: Unit, target: Unit) -> None:
    attack = unit.attack
    assert attack is not None
    amount = unit.stat("attack_damage", attack.damage)
    if attack.projectile_speed is None:
        damage(sim, target, amount, unit.id, "attack")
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
            on_hit=(),
            homing_target=target.id,
            attack_damage=amount,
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
        if not sim.map.grid.circle_clear(nxt, unit.radius, over_void=unit.forced):
            break  # hit a wall, or the edge of the void (pulled units are dragged across)
        unit.pos = nxt
        unit.facing = offset.angle()
        budget -= step
    else:
        return True
    unit.dash_to = None
    unit.forced = False
    _land(sim, unit)
    if unit.move_goal is not None:
        unit.path = sim.path_for(unit, unit.move_goal)
    return False


def _land(sim: "Simulation", unit: Unit) -> None:
    """Nobody is left over the void: a unit dragged out there goes to the nearest floor."""
    grid = sim.map.grid
    if grid.circle_clear(unit.pos, unit.radius):
        return
    cell = grid.nearest_walkable_cell(unit.pos)
    if cell is None:
        return
    cx, cy = cell  # the point of that cell closest to where the unit was, fully inside it
    margin = min(unit.radius + 0.01, 0.5)
    unit.pos = Vec2(
        min(max(unit.pos.x, cx + margin), cx + 1 - margin),
        min(max(unit.pos.y, cy + margin), cy + 1 - margin),
    )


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
    if p.attack_damage > 0:  # a basic attack landing
        damage(sim, target, p.attack_damage, p.owner, "attack")
    ctx = CastContext(
        p.owner, p.team, p.pos, p.pos, p.direction, target=target.id, triggered=p.triggered
    )
    run_effects(sim, p.on_hit, ctx)
