"""Fixed-timestep scheduling for the server loop."""

import time
from collections.abc import Callable


class TickClock:
    """Tells the loop how many simulation ticks are due, at a fixed rate.

    If the server falls far behind (e.g. it was paused in a debugger), the backlog is
    dropped instead of running hundreds of ticks in a burst.
    """

    def __init__(
        self,
        dt: float,
        now: Callable[[], float] = time.perf_counter,
        max_catch_up: int = 5,
    ) -> None:
        self.dt = dt
        self._now = now
        self._max_catch_up = max_catch_up
        self._next_tick = now()

    def due_ticks(self) -> int:
        """Number of ticks to run now; advances the schedule by that many."""
        current = self._now()
        if current < self._next_tick:
            return 0
        due = int((current - self._next_tick) // self.dt) + 1
        if due > self._max_catch_up:
            self._next_tick = current + self.dt
            return self._max_catch_up
        self._next_tick += due * self.dt
        return due

    def time_until_next(self) -> float:
        """Seconds to wait before the next tick is due (never negative)."""
        return max(0.0, self._next_tick - self._now())
