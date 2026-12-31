"""Minions: waves of small soldiers that walk their lane and fight whatever they meet.

Each wave comes out of both ends of every lane, one minion after another, and walks the
lane in single file towards the enemy's end: a minion keeps to the lane's line and waits
when the one ahead of it is too close. When an enemy comes within sight it locks onto it
and fights it until the target dies or gets further away than the leash; then it walks
back onto the line and on.

What it picks, in order: an enemy hero who just hurt an allied hero nearby (allies call
for help, and that wins even over the target it is locked on), then enemy minions, then
structures, then heroes (and dummies). The nearest one of the best kind wins. A minion
locked onto a hero switches as soon as a better kind of target comes within sight, unless
it is answering a call for help.

Turrets use the same call for help, then prefer minions over heroes (see
Simulation._pick_structure_target).
"""

import itertools
from typing import TYPE_CHECKING

from moba_shared.geometry import Vec2
from moba_shared.units import Unit

if TYPE_CHECKING:
    from moba_shared.simulation import Simulation

CALL_FOR_HELP = 1.5
"""Seconds: an allied hero hurt by an enemy hero this recently calls minions and turrets."""
HELP_RANGE = 1.5
"""Allied heroes up to this many times a minion's sight away can call it for help."""
AHEAD = 1.0
"""Cells: a minion heads for the point of its lane this far past the closest one. Off the
line (after a fight, a pull, a push) that brings it back onto it while it walks on."""
SPACING = 0.9
"""Cells between minions walking one behind the other."""
END = 0.3
"""A minion this close to the end of its lane has arrived, and waits there to fight."""
REPATH = 0.5
"""Seconds between path searches, when walls stand between a minion and its lane."""
SLANT = 0.8
"""How far sideways fighting minions push each other, for each cell they push apart."""
CORPSE_TIME = 3.0
"""Seconds a dead minion is kept, so clients see it fall, before it is removed."""


# --- waves --------------------------------------------------------------------------------


def update_waves(sim: "Simulation") -> None:
    """Start the waves that are due, let their minions out one by one, and clear away
    minions dead for a while."""
    for unit in [u for u in sim.units.values() if u.minion is not None and u.dead]:
        if sim.time - unit.died_at >= CORPSE_TIME:
            sim.remove_unit(unit.id)
    waves = sim.map.waves
    if waves is None or sim.data is None or waves.kind not in sim.data.minions:
        return
    minion = sim.data.minions[waves.kind]
    if sim.time >= waves.first:
        due = int((sim.time - waves.first) // waves.every) + 1
        if due > sim.waves_sent:
            sim.waves_sent = due
            gap = SPACING / minion.move_speed if minion.move_speed > 0 else 0.0
            for lane in range(len(sim.map.lanes)):
                for team in (0, 1):
                    sim.minion_queue += [
                        (sim.time + i * gap, team, lane) for i in range(waves.size)
                    ]
            sim.minion_queue.sort()
    while sim.minion_queue and sim.minion_queue[0][0] <= sim.time:
        _, team, lane = sim.minion_queue.pop(0)
        points = sim.map.lanes[lane]
        points = points if team == 0 else points[::-1]
        sim.spawn_minion(minion, team, points[0], points)


# --- following the lane ---------------------------------------------------------------------


def progress(lane: tuple[Vec2, ...], pos: Vec2) -> tuple[float, float]:
    """How far along the lane the point closest to `pos` is (in cells from its start), and
    how far `pos` is from the lane."""
    best, best_distance, walked = 0.0, float("inf"), 0.0
    for a, b in itertools.pairwise(lane):
        length = a.distance_to(b)
        t = _along(pos, a, b)
        distance = pos.distance_to(a + (b - a) * t)
        if distance < best_distance - 1e-9:
            best, best_distance = walked + t * length, distance
        walked += length
    return best, best_distance


def point_at(lane: tuple[Vec2, ...], s: float) -> Vec2:
    """The point `s` cells along the lane (its end, past the end)."""
    for a, b in itertools.pairwise(lane):
        length = a.distance_to(b)
        if s <= length:
            return a + (b - a) * (s / length) if length > 0 else a
        s -= length
    return lane[-1]


def lane_length(lane: tuple[Vec2, ...]) -> float:
    return sum(a.distance_to(b) for a, b in itertools.pairwise(lane))


def _along(p: Vec2, a: Vec2, b: Vec2) -> float:
    """How far along the segment a-b the point closest to p is, from 0 to 1."""
    ab = b - a
    length2 = ab.x * ab.x + ab.y * ab.y
    if length2 == 0:
        return 0.0
    return max(0.0, min(1.0, ((p - a).x * ab.x + (p - a).y * ab.y) / length2))


# --- thinking -----------------------------------------------------------------------------


def think(sim: "Simulation", unit: Unit) -> None:
    """A minion's turn, before it attacks and moves: choose a target, or walk the lane."""
    minion = sim.data.minions.get(unit.minion or "") if sim.data is not None else None
    if minion is None:
        return
    target = sim.living(unit.attack_target)
    if target is not None and unit.pos.distance_to(target.pos) > minion.leash:
        target = None  # it got away
    in_sight = [
        u for u in sim.units.values()
        if not u.dead and u.team != unit.team
        and unit.pos.distance_to(u.pos) <= minion.sight + u.radius
    ]  # fmt: skip
    callers = hero_attackers(sim, unit.team, unit.pos, minion.sight * HELP_RANGE)
    helping = [u for u in in_sight if u.id in callers]
    best = min(in_sight, key=lambda u: (_rank(u), _distance(unit, u), u.id), default=None)
    if helping and (target is None or target.id not in callers):
        target = _nearest(unit, helping)
    elif target is None or (
        target.id not in callers and best is not None and _rank(best) < _rank(target)
    ):
        target = best  # a better kind of target came along: minions before heroes
    if target is not None:
        if unit.attack_target != target.id:
            unit.attack_target = target.id
            unit.windup_until = None
            unit.path.clear()
        return
    if unit.attack_target is not None:  # done fighting: back to the lane
        unit.attack_target = None
        unit.windup_until = None
        unit.path.clear()
    _walk(sim, unit)


def _rank(u: Unit) -> int:
    """What a minion goes for first: minions, then structures, then heroes and dummies."""
    if u.minion is not None:
        return 0
    if u.structure is not None:
        return 1
    return 2


def _distance(a: Unit, b: Unit) -> float:
    return a.pos.distance_to(b.pos)


def _nearest(me: Unit, units: list[Unit]) -> Unit:
    return min(units, key=lambda u: (_distance(me, u), u.id))


def hero_attackers(sim: "Simulation", team: int, near: Vec2, radius: float) -> set[int]:
    """Enemy heroes that just hurt a hero of `team` standing within `radius` of `near`."""
    out: set[int] = set()
    for ally in sim.units.values():
        if ally.dead or ally.hero is None or ally.team != team:
            continue
        if ally.pos.distance_to(near) > radius:
            continue
        for source, at in ally.damaged_by.items():
            attacker = sim.living(source) if sim.time - at <= CALL_FOR_HELP else None
            if attacker is not None and attacker.hero is not None and attacker.team != team:
                out.add(attacker.id)
    return out


def _walk(sim: "Simulation", unit: Unit) -> None:
    """Walk the lane's line in single file: head for a point a little ahead on the line,
    and wait while another minion of the wave is just ahead."""
    lane = unit.lane
    if len(lane) < 2:
        unit.path.clear()
        return
    s, _ = progress(lane, unit.pos)
    if s >= lane_length(lane) - END or _blocked(sim, unit, s):
        unit.path.clear()  # at the enemy's end, or waiting for the one ahead
        return
    goal = point_at(lane, s + AHEAD)
    if sim.map.grid.segment_clear(unit.pos, goal, unit.radius):
        unit.path = [goal]
    elif not unit.path or sim.time >= unit.repath_at:
        unit.path = sim.path_for(unit, goal)  # walls in the way: walk around them
        unit.repath_at = sim.time + REPATH


def _blocked(sim: "Simulation", unit: Unit, s: float) -> bool:
    """True if another minion walking the same lane is just ahead of this one."""
    for other in sim.units.values():
        if other is unit or other.dead or other.minion is None or other.team != unit.team:
            continue
        if other.lane != unit.lane or unit.pos.distance_to(other.pos) >= SPACING:
            continue
        ahead, _ = progress(unit.lane, other.pos)
        if (ahead, other.id) > (s, unit.id):
            return True
    return False


def _unit(v: Vec2) -> Vec2:
    length = v.length()
    return Vec2(1.0, 0.0) if length == 0 else v * (1.0 / length)


# --- crowding -----------------------------------------------------------------------------


def separate(sim: "Simulation") -> None:
    """Minions push each other apart, so a wave spreads out instead of stacking up."""
    crowd = sorted((u for u in sim.units.values() if u.minion is not None and not u.dead), key=_id)
    for i, a in enumerate(crowd):
        for b in crowd[i + 1 :]:
            gap = a.pos.distance_to(b.pos)
            overlap = a.radius + b.radius - gap
            if overlap <= 0:
                continue
            away = _unit(b.pos - a.pos) if gap > 1e-6 else Vec2(0.0, 1.0)
            if a.attack_target is not None or b.attack_target is not None:
                away = _slanted(away, a.id + b.id)
            _nudge(sim, a, away * (-overlap / 2))
            _nudge(sim, b, away * (overlap / 2))


def _slanted(away: Vec2, key: int) -> Vec2:
    """A push turned partly sideways (left or right, from `key`): fighting minions that
    bump into each other slide past, so a column that meets an enemy fans out around it
    instead of queueing behind the one in front."""
    side = Vec2(-away.y, away.x) * (1.0 if key % 2 else -1.0)
    return _unit(away + side * SLANT)


def _id(u: Unit) -> int:
    return u.id


def _nudge(sim: "Simulation", unit: Unit, by: Vec2) -> None:
    moved = unit.pos + by
    if unit.dash_to is None and sim.map.grid.circle_clear(moved, unit.radius):
        unit.pos = moved
