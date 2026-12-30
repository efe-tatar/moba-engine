"""Hit feedback worked out on the client from health changes: flashes, numbers, health trails.

The server only sends health; any drop between two frames is a hit, any big rise a heal.
Using the interpolated view keeps the feedback in step with what is drawn.
"""

from dataclasses import dataclass

from moba_client.interpolation import UnitView

FLASH_TIME = 0.16
"""Seconds a hit unit is drawn whitened."""
NUMBER_TIME = 0.9
"""Seconds a damage number floats before it is gone."""
MERGE_TIME = 0.25
"""Hits on one unit this close together show as one number (a hit spreads over frames)."""
SMALL_HIT = 10
"""Hits below this (burn ticks) neither flash nor get a number of their own: they pool until
they add up to this much, so damage over time does not spray tiny numbers."""
HEAL_SHOWN = 15
"""Smaller rises are regeneration, not worth a number."""
TRAIL_HOLD = 0.45
"""The lost chunk of a health bar waits this long, then drains."""
TRAIL_DRAIN = 1.6
"""How fast it drains, in health bars per second."""


@dataclass(slots=True)
class FloatingNumber:
    unit: int
    amount: int
    born: float
    heal: bool
    lane: int
    """Small sideways offset, so numbers in a row do not stack on each other."""


class Feedback:
    def __init__(self) -> None:
        self.numbers: list[FloatingNumber] = []
        self.trail: dict[int, float] = {}
        """Unit id -> health the bar's "lost" chunk reaches down from."""
        self._health: dict[int, tuple[int, bool]] = {}
        self._hit_at: dict[int, float] = {}
        self._hold_until: dict[int, float] = {}
        self._pooled: dict[int, int] = {}
        self._lanes = 0

    def update(self, units: list[UnitView], now: float, dt: float) -> None:
        seen: set[int] = set()
        for u in units:
            seen.add(u.id)
            before = self._health.get(u.id)
            self._health[u.id] = (u.health, u.dead)
            if before is not None:
                old_health, was_dead = before
                change = u.health - old_health
                if change < 0:
                    self._hit(u.id, -change, now)
                elif change >= HEAL_SHOWN and not was_dead:  # (respawning is no heal)
                    self._add(u.id, change, now, heal=True)
            self._drain(u, now, dt)
        for table in (self._health, self.trail, self._hit_at, self._hold_until, self._pooled):
            for uid in [k for k in table if k not in seen]:
                del table[uid]
        self.numbers = [n for n in self.numbers if now - n.born < NUMBER_TIME and n.unit in seen]

    def flash(self, unit_id: int, now: float) -> float:
        """0..1: how white to draw this unit now."""
        at = self._hit_at.get(unit_id)
        if at is None:
            return 0.0
        return max(0.0, 1.0 - (now - at) / FLASH_TIME)

    def flashes(self, now: float) -> dict[int, float]:
        return {uid: f for uid in self._hit_at if (f := self.flash(uid, now)) > 0}

    def _hit(self, unit_id: int, amount: int, now: float) -> None:
        self._hold_until[unit_id] = now + TRAIL_HOLD
        if amount >= SMALL_HIT:
            self._hit_at[unit_id] = now
        if self._merge(unit_id, amount, now, heal=False):
            return
        pooled = self._pooled.get(unit_id, 0) + amount
        if pooled < SMALL_HIT:
            self._pooled[unit_id] = pooled
            return
        self._pooled[unit_id] = 0
        self._add(unit_id, pooled, now, heal=False)

    def _merge(self, unit_id: int, amount: int, now: float, heal: bool) -> bool:
        """Add to a number this unit just got, if there is one."""
        for n in reversed(self.numbers):
            if n.unit == unit_id and n.heal == heal and now - n.born < MERGE_TIME:
                n.amount += amount
                return True
        return False

    def _add(self, unit_id: int, amount: int, now: float, heal: bool) -> None:
        if self._merge(unit_id, amount, now, heal):
            return
        self._lanes += 1
        self.numbers.append(FloatingNumber(unit_id, amount, now, heal, self._lanes % 3 - 1))

    def _drain(self, u: UnitView, now: float, dt: float) -> None:
        trail = self.trail.get(u.id, float(u.health))
        if u.health >= trail or u.dead:
            trail = float(u.health)
        elif now >= self._hold_until.get(u.id, 0.0):
            trail = max(float(u.health), trail - TRAIL_DRAIN * u.max_health * dt)
        self.trail[u.id] = trail
