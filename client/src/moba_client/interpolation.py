"""Smooth display of server snapshots.

The client shows the world slightly in the past (DELAY_TICKS behind the newest snapshot)
so it nearly always has a snapshot on each side of the moment it draws, and blends them.
"""

import math
from dataclasses import dataclass

from moba_shared.constants import TICK_RATE
from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    EventState,
    PowerupState,
    ProjectileState,
    ResourceState,
    Snapshot,
    UnitState,
)

DELAY_TICKS = 3.0
"""About 100 ms at 30 Hz: hides one or two lost or late snapshots."""
HISTORY = 60
RESYNC_THRESHOLD = 30.0
"""If the display time drifts more than this many ticks off target, jump instead of easing."""


@dataclass(frozen=True, slots=True)
class UnitView:
    id: int
    team: int
    pos: Vec2
    facing: float
    kind: int = 0
    """Index in GameData.unit_kinds + 1 (hero or structure); 0 = unknown."""
    dead: bool = False
    flags: int = 0
    """UNIT_* bits from the protocol (stunned, slowed...)."""
    health: int = 1
    max_health: int = 1
    resources: tuple[ResourceState, ...] = ()
    shield: int = 0
    action: int = 0
    """UnitState.action: changes when the unit starts an attack or a cast."""


@dataclass(frozen=True, slots=True)
class ProjectileView:
    id: int
    owner: int
    visual: int
    pos: Vec2


class SnapshotBuffer:
    def __init__(self, tick_rate: int = TICK_RATE, delay_ticks: float = DELAY_TICKS) -> None:
        self.tick_rate = tick_rate
        self.delay_ticks = delay_ticks
        self.render_tick: float | None = None
        self._snapshots: list[Snapshot] = []
        self._events: dict[int, EventState] = {}

    @property
    def latest(self) -> Snapshot | None:
        return self._snapshots[-1] if self._snapshots else None

    def add(self, snapshot: Snapshot) -> None:
        for event in snapshot.events:
            self._events.setdefault(event.id, event)
        latest = self.latest
        if latest is not None and snapshot.tick <= latest.tick:
            return  # late or duplicate packet: we already have something newer
        self._snapshots.append(snapshot)
        del self._snapshots[:-HISTORY]

    def advance(self, dt: float) -> None:
        """Move the display time forward by dt seconds, easing towards the target delay."""
        latest = self.latest
        if latest is None:
            return
        target = latest.tick - self.delay_ticks
        if self.render_tick is None or abs(target - self.render_tick) > RESYNC_THRESHOLD:
            self.render_tick = target
        else:
            self.render_tick += dt * self.tick_rate
            self.render_tick += (target - self.render_tick) * min(1.0, dt * 2.0)
        self._forget_old_events()

    def units(self) -> list[UnitView]:
        """Every unit as it should be drawn right now."""
        pair = self._bracket()
        if pair is None:
            return []
        before, after, alpha = pair
        old = {u.id: u for u in before.units}
        return [_blend(old[u.id], u, alpha) if u.id in old else _view(u) for u in after.units]

    def projectiles(self) -> list[ProjectileView]:
        pair = self._bracket()
        if pair is None:
            return []
        before, after, alpha = pair
        old = {p.id: p for p in before.projectiles}
        return [
            _blend_projectile(old[p.id], p, alpha) if p.id in old else _projectile(p)
            for p in after.projectiles
        ]

    def powerups(self) -> list[PowerupState]:
        """Power-ups that are up at the display time (they never move, so no blending)."""
        pair = self._bracket()
        return list(pair[1].powerups) if pair is not None else []

    def events(self) -> list[tuple[EventState, float]]:
        """Visual events showing right now, with their age in seconds."""
        if self.render_tick is None:
            return []
        out: list[tuple[EventState, float]] = []
        for event in self._events.values():
            age = (self.render_tick - event.tick) / self.tick_rate
            if 0 <= age < event.duration:
                out.append((event, age))
        return out

    def _bracket(self) -> tuple[Snapshot, Snapshot, float] | None:
        """The snapshots around the display time, and how far between them it is (0..1)."""
        if not self._snapshots or self.render_tick is None:
            return None
        t = self.render_tick
        after = next((s for s in self._snapshots if s.tick >= t), self._snapshots[-1])
        index = self._snapshots.index(after)
        if index == 0 or after.tick <= t:
            return after, after, 1.0
        before = self._snapshots[index - 1]
        return before, after, (t - before.tick) / (after.tick - before.tick)

    def _forget_old_events(self) -> None:
        assert self.render_tick is not None
        horizon = self.render_tick - 10 * self.tick_rate
        for eid in [
            e.id for e in self._events.values() if e.tick + e.duration * self.tick_rate < horizon
        ]:
            del self._events[eid]


def _view(u: UnitState) -> UnitView:
    return _view_at(u, u.pos, u.facing)


def _blend(a: UnitState, b: UnitState, alpha: float) -> UnitView:
    if a.dead != b.dead:
        return _view(b)  # died or respawned: do not slide across the map
    pos = a.pos + (b.pos - a.pos) * alpha
    turn = (b.facing - a.facing + math.pi) % math.tau - math.pi  # shortest way round
    facing = a.facing + turn * alpha
    return _view_at(b, pos, facing)


def _view_at(u: UnitState, pos: Vec2, facing: float) -> UnitView:
    return UnitView(
        id=u.id,
        team=u.team,
        pos=pos,
        facing=facing,
        kind=u.kind,
        dead=u.dead,
        flags=u.flags,
        health=u.health,
        max_health=u.max_health,
        resources=u.resources,
        shield=u.shield,
        action=u.action,
    )


def _projectile(p: ProjectileState) -> ProjectileView:
    return ProjectileView(p.id, p.owner, p.visual, p.pos)


def _blend_projectile(a: ProjectileState, b: ProjectileState, alpha: float) -> ProjectileView:
    return ProjectileView(b.id, b.owner, b.visual, a.pos + (b.pos - a.pos) * alpha)
