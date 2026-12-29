import math

import pytest
from helpers import make_map

from moba_shared.commands import MoveCommand, StopCommand
from moba_shared.geometry import Vec2
from moba_shared.simulation import Simulation

OPEN = make_map(*["." * 20] * 10)


def run(sim: Simulation, ticks: int) -> None:
    for _ in range(ticks):
        sim.step()


def test_unit_moves_at_its_speed() -> None:
    sim = Simulation(OPEN, dt=0.1)
    unit = sim.spawn_unit(team=0, pos=Vec2(1.5, 1.5), speed=4.0)
    sim.submit(MoveCommand(unit.id, Vec2(11.5, 1.5)))
    run(sim, 10)  # 1 second at 4 cells/s
    assert unit.pos.x == pytest.approx(5.5)
    assert unit.facing == pytest.approx(0.0)


def test_unit_stops_exactly_at_target() -> None:
    sim = Simulation(OPEN, dt=0.1)
    unit = sim.spawn_unit(team=0, pos=Vec2(1.5, 1.5))
    sim.submit(MoveCommand(unit.id, Vec2(3.0, 4.0)))
    run(sim, 100)
    assert unit.pos == Vec2(3.0, 4.0)
    assert not unit.path
    assert unit.facing == pytest.approx(math.atan2(2.5, 1.5))


def test_commands_apply_on_the_next_step() -> None:
    sim = Simulation(OPEN, dt=0.1)
    unit = sim.spawn_unit(team=0, pos=Vec2(1.5, 1.5))
    sim.submit(MoveCommand(unit.id, Vec2(9.5, 1.5)))
    assert unit.pos == Vec2(1.5, 1.5)
    sim.step()
    assert unit.pos.x > 1.5
    assert sim.tick == 1


def test_stop_command() -> None:
    sim = Simulation(OPEN, dt=0.1)
    unit = sim.spawn_unit(team=0, pos=Vec2(1.5, 1.5))
    sim.submit(MoveCommand(unit.id, Vec2(15.5, 1.5)))
    run(sim, 3)
    sim.submit(StopCommand(unit.id))
    run(sim, 1)
    stopped_at = unit.pos
    run(sim, 10)
    assert unit.pos == stopped_at


def test_new_move_replaces_the_old_one() -> None:
    sim = Simulation(OPEN, dt=0.1)
    unit = sim.spawn_unit(team=0, pos=Vec2(5.5, 5.5))
    sim.submit(MoveCommand(unit.id, Vec2(15.5, 5.5)))
    sim.step()
    sim.submit(MoveCommand(unit.id, Vec2(1.5, 5.5)))
    run(sim, 100)
    assert unit.pos == Vec2(1.5, 5.5)


def test_command_for_unknown_unit_is_ignored() -> None:
    sim = Simulation(OPEN)
    sim.submit(MoveCommand(999, Vec2(1.5, 1.5)))
    sim.step()


def test_cannot_spawn_inside_terrain() -> None:
    sim = Simulation(make_map("###", "#.#", "###"))
    with pytest.raises(ValueError, match="inside terrain"):
        sim.spawn_unit(team=0, pos=Vec2(0.5, 0.5))


def test_walks_around_walls_without_entering_them() -> None:
    sim = Simulation(make_map("........", "...#....", "...#....", "...#....", "........"))
    unit = sim.spawn_unit(team=0, pos=Vec2(1.5, 2.5))
    sim.submit(MoveCommand(unit.id, Vec2(6.5, 2.5)))
    for _ in range(200):
        sim.step()
        assert sim.map.grid.circle_clear(unit.pos, unit.radius - 1e-6)
    assert unit.pos == Vec2(6.5, 2.5)


def test_simulation_is_deterministic() -> None:
    def play() -> list[Vec2]:
        sim = Simulation(make_map("........", "...#....", "...#....", "........"))
        a = sim.spawn_unit(team=0, pos=Vec2(1.5, 1.5))
        b = sim.spawn_unit(team=1, pos=Vec2(6.5, 2.5))
        sim.submit(MoveCommand(a.id, Vec2(6.5, 1.5)))
        sim.submit(MoveCommand(b.id, Vec2(0.5, 3.5)))
        run(sim, 50)
        return [a.pos, b.pos]

    assert play() == play()
