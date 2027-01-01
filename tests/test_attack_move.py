"""Attack-move: walk to a point, fight the enemies met on the way, then go on."""

import dataclasses
from pathlib import Path

from helpers import make_map

from moba_shared.combat import damage
from moba_shared.commands import AttackMoveCommand, MoveCommand, StopCommand
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.simulation import ATTACK_MOVE_LEASH, ATTACK_MOVE_REACH, Simulation
from moba_shared.units import Unit

DATA = load_game_data(Path(__file__).parent.parent / "data")
YUSUF = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
HOOKER = dataclasses.replace(DATA.heroes["hooker"], health_regen=0.0)
WEAK = dataclasses.replace(DATA.heroes["yusuf"], health=120.0, health_regen=0.0)
"""Goes down to three of Yusuf's bolts."""
OPEN = make_map(*["." * 40] * 12)
GOAL = Vec2(35.5, 5.5)


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def attack_move(sim: Simulation, unit: Unit, goal: Vec2 = GOAL) -> None:
    sim.submit(AttackMoveCommand(unit.id, goal))
    sim.step()


def test_walks_to_the_point_with_nobody_on_the_way() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(3.5, 5.5))
    attack_move(sim, hero)
    run_for(sim, 10)
    assert hero.pos.distance_to(GOAL) < 0.01
    assert hero.attack_move is None  # arrived: the order is over


def test_stops_to_fight_an_enemy_on_the_way_then_goes_on() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(3.5, 5.5))
    enemy = sim.spawn_hero(WEAK, team=2, pos=Vec2(15.5, 5.5))
    attack_move(sim, hero)
    run_for(sim, 2.5)
    assert hero.attack_target == enemy.id
    assert hero.pos.x < enemy.pos.x  # it stopped in range instead of walking past
    run_for(sim, 6)
    assert enemy.dead
    run_for(sim, 10)
    assert hero.pos.distance_to(GOAL) < 0.01


def test_melee_heroes_pick_fights_a_little_beyond_their_reach() -> None:
    sim = Simulation(OPEN, DATA)
    hooker = sim.spawn_hero(HOOKER, team=1, pos=Vec2(3.5, 5.5))
    gap = ATTACK_MOVE_REACH - 0.5  # well past Hooker's punch, inside attack-move's reach
    side = sim.spawn_hero(YUSUF, team=2, pos=Vec2(10.5, 5.5 + gap + 0.8))
    attack_move(sim, hooker)
    run_for(sim, 3)
    assert hooker.attack_target == side.id


def test_allies_are_left_alone() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(3.5, 5.5))
    sim.spawn_hero(YUSUF, team=1, pos=Vec2(8.5, 5.5))
    attack_move(sim, hero)
    run_for(sim, 10)
    assert hero.attack_target is None
    assert hero.pos.distance_to(GOAL) < 0.01


def test_the_nearest_enemy_is_picked() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(10.5, 5.5))
    far = sim.spawn_hero(YUSUF, team=2, pos=Vec2(15.0, 5.5))
    near = sim.spawn_hero(YUSUF, team=2, pos=Vec2(13.0, 5.5))
    attack_move(sim, hero)
    assert hero.attack_target == near.id
    assert hero.attack_target != far.id


def test_an_enemy_that_runs_off_is_let_go() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(HOOKER, team=1, pos=Vec2(3.5, 5.5))
    enemy = sim.spawn_hero(YUSUF, team=2, pos=Vec2(6.5, 5.5))
    attack_move(sim, hero)
    assert hero.attack_target == enemy.id
    enemy.pos = Vec2(6.5 + ATTACK_MOVE_REACH + ATTACK_MOVE_LEASH + 2, 1.5)  # gets away
    sim.step()
    assert hero.attack_target is None
    assert hero.attack_move == GOAL  # back on the way


def test_a_move_or_stop_order_ends_the_attack_move() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(3.5, 5.5))
    attack_move(sim, hero)
    sim.submit(MoveCommand(hero.id, Vec2(3.5, 9.5)))
    sim.step()
    assert hero.attack_move is None
    attack_move(sim, hero)
    sim.submit(StopCommand(hero.id))
    sim.step()
    assert hero.attack_move is None
    assert not hero.path


def test_dying_ends_the_attack_move() -> None:
    sim = Simulation(OPEN, DATA)
    hero = sim.spawn_hero(YUSUF, team=1, pos=Vec2(3.5, 5.5))
    attack_move(sim, hero)
    hero.health = 1.0
    damage(sim, hero, 10.0, hero.id)
    assert hero.dead
    assert hero.attack_move is None
