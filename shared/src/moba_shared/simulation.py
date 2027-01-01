"""The game simulation: advances the world one fixed tick at a time.

It never reads the clock, does no I/O and uses no randomness of its own, so the same
commands always give the same result. That makes it easy to test and to run on the server.
"""

import math

from moba_shared import combat, minions
from moba_shared.commands import (
    AttackCommand,
    AttackMoveCommand,
    CastCommand,
    Command,
    MoveCommand,
    StopCommand,
)
from moba_shared.constants import TICK_DT
from moba_shared.effects import Effect, Visual
from moba_shared.game_data import DummyDef, GameData, HeroDef, MinionDef, StructureDef
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData
from moba_shared.pathfinding import find_path
from moba_shared.units import (
    AbilitySlot,
    EventKind,
    LivePowerup,
    LiveProjectile,
    LiveZone,
    Orb,
    Pool,
    Unit,
    VisualEvent,
)

ATTACK_MOVE_REACH = 3.0
"""An attack-moving unit picks a fight with an enemy this close (edge to edge), or within its
attack range if that is longer, so melee heroes don't walk past what is next to them."""
ATTACK_MOVE_LEASH = 2.0
"""It gives up on that enemy, and walks on, once the enemy is this much further away."""
EVENT_LIFETIME_TICKS = 30
"""Visual events are kept this long so every client gets them, even after packet loss."""


class Simulation:
    def __init__(
        self, map_data: MapData, data: GameData | None = None, dt: float = TICK_DT
    ) -> None:
        self.map = map_data
        self.data = data
        self.dt = dt
        self.tick = 0
        self.units: dict[int, Unit] = {}
        self.projectiles: dict[int, LiveProjectile] = {}
        self.zones: list[LiveZone] = []
        self.events: list[VisualEvent] = []
        self.deaths: list[tuple[int, int]] = []
        """(unit, killer) pairs from the last step."""
        self._pending: list[Command] = []
        self._scheduled: list[tuple[float, int, tuple[Effect, ...], combat.CastContext]] = []
        self._next_id = 1
        self.waves_sent = 0
        """Minion waves started so far."""
        self.minion_queue: list[tuple[float, int, int]] = []
        """Minions still to come out of a wave: (time, team, lane index), soonest first."""
        self.powerups: list[LivePowerup] = []
        for spot in map_data.powerups:
            powerup = data.powerups.get(spot.kind) if data is not None else None
            if powerup is None:
                raise ValueError(f"the map uses unknown power-up {spot.kind!r}")
            self.powerups.append(
                LivePowerup(self.new_id(), spot.kind, spot.pos, powerup.first_spawn)
            )

    @property
    def time(self) -> float:
        """Simulated seconds since the start."""
        return self.tick * self.dt

    def new_id(self) -> int:
        self._next_id += 1
        return self._next_id - 1

    # --- world setup ----------------------------------------------------------------------

    def spawn_unit(self, team: int, pos: Vec2, radius: float = 0.4, speed: float = 4.0) -> Unit:
        if not self.map.grid.circle_clear(pos, radius):
            raise ValueError(f"cannot spawn a unit inside terrain at ({pos.x}, {pos.y})")
        unit = Unit(self.new_id(), team, pos, radius=radius, speed=speed)
        self.units[unit.id] = unit
        return unit

    def spawn_hero(self, hero: HeroDef, team: int, pos: Vec2) -> Unit:
        unit = self.spawn_unit(team, pos, radius=hero.radius, speed=hero.move_speed)
        unit.hero = hero.id
        unit.base_max_health = unit.max_health = unit.health = hero.health
        unit.health_regen = hero.health_regen
        unit.attack = hero.attack
        unit.pools = [Pool(p.resource, p.start, p.max, p.regen, p.start) for p in hero.pools]
        unit.slots = [AbilitySlot(a) for a in hero.abilities]
        if hero.orb is not None:
            unit.orb = Orb(unit.id, pos, hero.orb.leash, hero.orb.return_speed, attached=unit.id)
        return unit

    def spawn_structure(self, structure: StructureDef, team: int, pos: Vec2) -> Unit:
        """A unit that never moves; it stands on obstacle cells, so no clearance check."""
        unit = Unit(self.new_id(), team, pos, radius=structure.radius, speed=0.0)
        unit.structure = structure.id
        unit.base_max_health = unit.max_health = unit.health = structure.health
        unit.attack = structure.attack
        self.units[unit.id] = unit
        return unit

    def spawn_dummy(self, dummy: DummyDef, team: int, pos: Vec2) -> Unit:
        """A training dummy: it stands where it is put, and comes back there."""
        unit = self.spawn_unit(team, pos, radius=dummy.radius, speed=0.0)
        unit.dummy = dummy.id
        unit.base_max_health = unit.max_health = unit.health = dummy.health
        unit.home = pos
        return unit

    def spawn_minion(self, minion: MinionDef, team: int, pos: Vec2, lane: tuple[Vec2, ...]) -> Unit:
        """A lane soldier that walks `lane` (its points, in walking order)."""
        unit = self.spawn_unit(team, pos, radius=minion.radius, speed=minion.move_speed)
        unit.minion = minion.id
        unit.base_max_health = unit.max_health = unit.health = minion.health
        unit.attack = minion.attack
        unit.lane = lane
        return unit

    def respawn(self, unit_id: int, pos: Vec2) -> None:
        unit = self.units[unit_id]
        unit.dead = False
        unit.pos = pos
        unit.health = unit.max_health
        unit.damaged_by.clear()
        unit.path.clear()
        if unit.orb is not None:  # the orb comes back with its owner
            unit.orb.pos, unit.orb.attached = pos, unit.id
            unit.orb.flying_to = unit.orb.follow = None
        for pool in unit.pools:
            pool.value = pool.start

    def remove_unit(self, unit_id: int) -> None:
        self.units.pop(unit_id, None)

    # --- used by combat -------------------------------------------------------------------

    def living(self, unit_id: int | None) -> Unit | None:
        unit = self.units.get(unit_id) if unit_id is not None else None
        return unit if unit is not None and not unit.dead else None

    def path_for(self, unit: Unit, goal: Vec2) -> list[Vec2]:
        return find_path(self.map.grid, unit.pos, goal, unit.radius)

    def add_projectile(self, projectile: LiveProjectile) -> None:
        self.projectiles[projectile.id] = projectile

    def schedule(self, at: float, effects: tuple[Effect, ...], ctx: combat.CastContext) -> None:
        self._scheduled.append((at, self.new_id(), effects, ctx))

    def emit(
        self,
        kind: EventKind,
        visual: Visual,
        pos: Vec2,
        radius: float,
        direction: float,
        angle: float,
        duration: float,
    ) -> None:
        event = VisualEvent(
            self.new_id(), self.tick, kind, visual, pos, radius, direction, angle, duration
        )
        self.events.append(event)

    # --- stepping -------------------------------------------------------------------------

    def submit(self, command: Command) -> None:
        """Queue a command; it takes effect at the start of the next step."""
        self._pending.append(command)

    def step(self) -> None:
        self.deaths.clear()
        for command in self._pending:
            self._apply(command)
        self._pending.clear()
        minions.update_waves(self)

        for unit in list(self.units.values()):
            if not unit.dead:
                combat.update_statuses(self, unit)

        due = [s for s in self._scheduled if s[0] <= self.time]
        self._scheduled = [s for s in self._scheduled if s[0] > self.time]
        for _, _, effects, ctx in sorted(due, key=lambda s: (s[0], s[1])):
            combat.run_effects(self, effects, ctx)

        for unit in list(self.units.values()):
            if not unit.dead:
                self._act(unit)
        minions.separate(self)
        self._pick_up_powerups()

        for unit in list(self.units.values()):
            if unit.orb is not None and not unit.dead:
                combat.update_orb(self, unit)
        self.zones = [z for z in self.zones if combat.update_zone(self, z)]

        for projectile in list(self.projectiles.values()):
            if not combat.update_projectile(self, projectile):
                del self.projectiles[projectile.id]

        self.tick += 1
        self.events = [e for e in self.events if e.tick > self.tick - EVENT_LIFETIME_TICKS]

    def _act(self, unit: Unit) -> None:
        """A living unit's turn: dash, or attack and walk."""
        if combat.update_dash(self, unit):
            return
        if unit.stunned(self.time):
            return  # keeps its orders and carries on once the stun ends
        if unit.structure is not None:
            self._pick_structure_target(unit)
        elif unit.minion is not None:
            minions.think(self, unit)
        elif unit.attack_move is not None:
            self._attack_move(unit, unit.attack_move)
        combat.update_attack(self, unit)
        if unit.windup_until is None:
            self._move(unit)

    def _apply(self, command: Command) -> None:
        unit = self.living(command.unit_id)
        if unit is None:
            return  # the unit may have died since the command was sent
        match command:
            case MoveCommand(target=target):
                unit.attack_move = None
                unit.attack_target = None
                unit.windup_until = None
                unit.move_goal = target
                if unit.dash_to is None:
                    unit.path = self.path_for(unit, target)
            case StopCommand():
                unit.attack_move = None
                unit.path.clear()
                unit.move_goal = None
                unit.attack_target = None
                unit.windup_until = None
            case AttackCommand(target_id=target_id):
                if target_id != unit.id:
                    unit.attack_move = None
                    unit.attack_target = target_id
                    unit.move_goal = None
            case CastCommand(slot=slot, target=target):
                combat.cast(self, unit, slot, target)
            case AttackMoveCommand(target=target):
                unit.attack_move = target
                unit.attack_target = None
                unit.windup_until = None
                unit.move_goal = target
                if unit.dash_to is None:
                    unit.path = self.path_for(unit, target)

    def _attack_move(self, unit: Unit, goal: Vec2) -> None:
        """Keep the fight it picked while the enemy stays close; else pick the nearest enemy
        in reach; else walk on to the goal. With no fight and no path left, it has arrived."""
        reach = ATTACK_MOVE_REACH
        if unit.attack is not None:
            reach = max(reach, unit.stat("attack_range", unit.attack.range))

        def gap(other: Unit) -> float:
            return unit.pos.distance_to(other.pos) - other.radius - unit.radius

        target = self.living(unit.attack_target)
        if target is not None and target.team == unit.team:
            target = None
        if target is not None and gap(target) > reach + ATTACK_MOVE_LEASH:
            target = None  # it got away: let it go
        if target is None and unit.attack_target is not None:
            unit.attack_target = None  # its fight is over: back on the way
            unit.windup_until = None
            unit.move_goal = goal
            unit.path = self.path_for(unit, goal)
        if target is None and unit.attack is not None:
            enemies = [
                u for u in self.units.values()
                if not u.dead and u.team != unit.team and gap(u) <= reach
            ]  # fmt: skip
            best = min(enemies, key=lambda u: (gap(u), u.id), default=None)
            if best is not None:
                unit.attack_target = best.id
                return
        if target is None and not unit.path:
            unit.attack_move = None

    def _pick_up_powerups(self) -> None:
        """A living hero touching a power-up that is up takes it (the oldest hero, if two
        arrive together): its effects run on that hero, and the spot waits to respawn."""
        if self.data is None:
            return
        for spot in self.powerups:
            if self.time < spot.ready_at:
                continue
            powerup = self.data.powerups[spot.kind]
            taker = next(
                (
                    u for u in self.units.values()
                    if u.hero is not None and not u.dead
                    and u.pos.distance_to(spot.pos) <= powerup.radius + u.radius
                ),
                None,
            )  # fmt: skip
            if taker is None:
                continue
            spot.ready_at = self.time + powerup.respawn
            self.emit(EventKind.BURST, Visual.PICKUP, spot.pos, 1.0, 0.0, math.tau, 0.5)
            ctx = combat.CastContext(
                taker.id, taker.team, taker.pos, taker.pos, Vec2.from_angle(taker.facing),
                target=taker.id,
            )  # fmt: skip
            combat.run_effects(self, powerup.effects, ctx)

    def _pick_structure_target(self, unit: Unit) -> None:
        """Turrets keep shooting their target while it stays in range. A new target is an
        enemy hero who just hurt an allied hero in range, else the nearest minion, else the
        nearest hero. An ally's call for help also pulls a turret off its target."""
        if unit.attack is None:
            return
        reach = unit.attack.range

        def in_range(other: Unit) -> bool:
            return unit.pos.distance_to(other.pos) <= reach + other.radius

        callers = minions.hero_attackers(self, unit.team, unit.pos, reach)
        current = self.living(unit.attack_target)
        if current is not None and in_range(current) and (not callers or current.id in callers):
            return
        enemies = [
            u for u in self.units.values()
            if not u.dead and u.team != unit.team and in_range(u)
            and u.structure is None and u.dummy is None
        ]  # fmt: skip
        best = min(
            enemies,
            key=lambda u: (
                u.id not in callers,
                u.minion is None,
                unit.pos.distance_to(u.pos),
                u.id,
            ),
            default=None,
        )
        if best is None or best.id != unit.attack_target:
            unit.windup_until = None  # a new target (or none): start the next shot afresh
        unit.attack_target = best.id if best else None

    def _move(self, unit: Unit) -> None:
        budget = unit.current_speed() * self.dt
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
        if not unit.path and unit.attack_target is None:
            unit.move_goal = None
