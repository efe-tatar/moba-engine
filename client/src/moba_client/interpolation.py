"""Smooth display of server snapshots.

The client shows the world slightly in the past (DELAY_TICKS behind the newest snapshot)
so it nearly always has a snapshot on each side of the moment it draws, and blends them.
"""

import math
from dataclasses import dataclass

from moba_shared.constants import TICK_RATE
from moba_shared.geometry import Vec2
from moba_shared.protocol import Snapshot, UnitState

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


class SnapshotBuffer:
    def __init__(self, tick_rate: int = TICK_RATE, delay_ticks: float = DELAY_TICKS) -> None:
        self.tick_rate = tick_rate
        self.delay_ticks = delay_ticks
        self.render_tick: float | None = None
        self._snapshots: list[Snapshot] = []

    @property
    def latest(self) -> Snapshot | None:
        return self._snapshots[-1] if self._snapshots else None

    def add(self, snapshot: Snapshot) -> None:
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
            return
        self.render_tick += dt * self.tick_rate
        self.render_tick += (target - self.render_tick) * min(1.0, dt * 2.0)

    def units(self) -> list[UnitView]:
        """Every unit as it should be drawn right now."""
        if not self._snapshots or self.render_tick is None:
            return []
        t = self.render_tick
        after = next((s for s in self._snapshots if s.tick >= t), self._snapshots[-1])
        index = self._snapshots.index(after)
        if index == 0 or after.tick <= t:
            return [_view(u) for u in after.units]
        before = self._snapshots[index - 1]
        alpha = (t - before.tick) / (after.tick - before.tick)
        old = {u.id: u for u in before.units}
        return [_blend(old[u.id], u, alpha) if u.id in old else _view(u) for u in after.units]


def _view(u: UnitState) -> UnitView:
    return UnitView(u.id, u.team, u.pos, u.facing)


def _blend(a: UnitState, b: UnitState, alpha: float) -> UnitView:
    pos = a.pos + (b.pos - a.pos) * alpha
    turn = (b.facing - a.facing + math.pi) % math.tau - math.pi  # shortest way round
    return UnitView(b.id, b.team, pos, a.facing + turn * alpha)
