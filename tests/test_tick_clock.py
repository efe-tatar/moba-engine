from moba_server.tick_clock import TickClock


class FakeTime:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_first_tick_is_due_immediately() -> None:
    clock = TickClock(0.1, now=FakeTime())
    assert clock.due_ticks() == 1
    assert clock.due_ticks() == 0


def test_ticks_follow_elapsed_time() -> None:
    t = FakeTime()
    clock = TickClock(0.1, now=t)
    clock.due_ticks()
    t.t = 0.35
    assert clock.due_ticks() == 3
    assert abs(clock.time_until_next() - 0.05) < 1e-9


def test_large_backlog_is_capped() -> None:
    t = FakeTime()
    clock = TickClock(0.1, now=t, max_catch_up=5)
    clock.due_ticks()
    t.t = 100.0
    assert clock.due_ticks() == 5
    assert clock.due_ticks() == 0
