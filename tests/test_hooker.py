"""Hooker's kit, and the building blocks it uses: pull, speed, stun, empowered attacks."""

import dataclasses
from pathlib import Path

import pytest
from helpers import first_effect, make_map

from moba_shared.commands import AttackCommand, CastCommand, MoveCommand
from moba_shared.effects import Damage
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.simulation import Simulation
from moba_shared.units import Action, Unit

DATA = load_game_data(Path(__file__).parent.parent / "data")
HOOKER = dataclasses.replace(DATA.heroes["hooker"], health_regen=0.0)
DUMMY = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
OPEN = make_map(*["." * 30] * 12)
HOOK, OVERDRIVE, PUNCH, SHOCKWAVE = range(4)
HP = DUMMY.health
HOOKED = first_effect(DATA.abilities["hooker_hook"], Damage).amount
JAB = HOOKER.attack.damage
PUNCHED = first_effect(DATA.abilities["hooker_power_punch"], Damage).amount
SLAM = first_effect(DATA.abilities["hooker_shockwave"], Damage).amount


def setup() -> tuple[Simulation, Unit, Unit]:
    sim = Simulation(OPEN, DATA)
    hooker = sim.spawn_hero(HOOKER, team=1, pos=Vec2(3.5, 5.5))
    target = sim.spawn_hero(DUMMY, team=2, pos=Vec2(10.5, 5.5))
    return sim, hooker, target


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def test_hook_pulls_the_enemy_next_to_hooker() -> None:
    sim, hooker, target = setup()
    sim.submit(CastCommand(hooker.id, HOOK, target.pos))
    run_for(sim, 1.5)
    assert target.health == HP - HOOKED
    gap = hooker.pos.distance_to(target.pos) - hooker.radius - target.radius
    assert gap == pytest.approx(0.15, abs=0.05)


def test_hook_drags_across_water_onto_hookers_deck() -> None:
    # Two decks with water between them; Hooker stands right at the edge of his, so the spot
    # in front of him is over the water: the target is put on the nearest floor.
    sim = Simulation(make_map(*["......~~~~~~......"] * 5), DATA)
    hooker = sim.spawn_hero(HOOKER, team=1, pos=Vec2(5.5, 2.5))
    target = sim.spawn_hero(DUMMY, team=2, pos=Vec2(13.5, 2.5))
    sim.submit(CastCommand(hooker.id, HOOK, target.pos))
    run_for(sim, 1.5)
    assert target.health == HP - HOOKED
    assert target.pos.x < 6  # on Hooker's deck, not left in the water
    assert sim.map.grid.circle_clear(target.pos, target.radius)


def test_a_pull_that_ends_over_water_lands_on_the_nearest_floor() -> None:
    # Hooker is on a one-cell rock: the target cannot stop in front of him, so it ends on it.
    sim = Simulation(make_map("~~~~~~~~~......", "~~.~~~~~~......", "~~~~~~~~~......"), DATA)
    hooker = sim.spawn_hero(HOOKER, team=1, pos=Vec2(2.5, 1.5))
    target = sim.spawn_hero(DUMMY, team=2, pos=Vec2(11.5, 1.5))
    sim.submit(CastCommand(hooker.id, HOOK, target.pos))
    run_for(sim, 1.5)
    assert target.health == HP - HOOKED
    assert sim.map.grid.cell_of(target.pos) == (2, 1)
    assert sim.map.grid.circle_clear(target.pos, target.radius)


def test_pulled_units_cannot_act_and_lose_their_move_order() -> None:
    sim, hooker, target = setup()
    sim.submit(MoveCommand(target.id, Vec2(25.5, 5.5)))
    sim.submit(CastCommand(hooker.id, HOOK, target.pos))
    for _ in range(30):  # the hook has to catch up with a fleeing target
        sim.step()
        if target.forced:
            break
    assert target.forced
    sim.submit(CastCommand(target.id, 0, hooker.pos))  # cannot cast while being dragged
    sim.step()
    assert target.slots[0].ready_at == 0.0
    run_for(sim, 2.0)
    assert target.pos.x < 6  # did not walk away after the pull


def test_hook_misses_when_aimed_elsewhere() -> None:
    sim, hooker, target = setup()
    sim.submit(CastCommand(hooker.id, HOOK, Vec2(3.5, 11.5)))
    run_for(sim, 1.5)
    assert target.health == HP
    assert target.pos == Vec2(10.5, 5.5)


def test_overdrive_speeds_up_then_slows_down() -> None:
    sim, hooker, _ = setup()
    base = hooker.current_speed()
    sim.submit(CastCommand(hooker.id, OVERDRIVE, hooker.pos))
    sim.step()
    assert hooker.current_speed() == pytest.approx(base * 1.6)
    run_for(sim, 4.1)
    assert hooker.current_speed() == pytest.approx(base * 0.7)
    run_for(sim, 1.6)
    assert hooker.current_speed() == pytest.approx(base)


def test_speed_changes_affect_movement() -> None:
    sim, hooker, _ = setup()
    sim.submit(CastCommand(hooker.id, OVERDRIVE, hooker.pos))
    sim.submit(MoveCommand(hooker.id, Vec2(29.5, 5.5)))
    run_for(sim, 1.0)
    assert hooker.pos.x - 3.5 == pytest.approx(HOOKER.move_speed * 1.6, abs=0.15)


def test_power_punch_empowers_one_attack() -> None:
    sim, hooker, target = setup()
    target.pos = Vec2(5.0, 5.5)
    sim.submit(CastCommand(hooker.id, PUNCH, hooker.pos))
    sim.submit(AttackCommand(hooker.id, target.id))
    run_for(sim, 0.4)
    assert target.health == HP - JAB - PUNCHED
    assert target.stunned(sim.time)
    assert not hooker.has_trigger("attack_hit")  # used up
    run_for(sim, 1.2)
    assert target.health == HP - JAB - PUNCHED - JAB  # the next punch is a normal one


def test_power_punch_expires() -> None:
    sim, hooker, _ = setup()
    sim.submit(CastCommand(hooker.id, PUNCH, hooker.pos))
    run_for(sim, 5.1)
    assert not hooker.has_trigger("attack_hit")


def test_stunned_units_cannot_move_attack_or_cast() -> None:
    sim, hooker, target = setup()
    target.stunned_until = 1.0
    start = target.pos
    sim.submit(MoveCommand(target.id, Vec2(20.5, 5.5)))
    sim.submit(CastCommand(target.id, 0, hooker.pos))
    run_for(sim, 0.9)
    assert target.pos == start
    assert not sim.projectiles
    run_for(sim, 1.0)
    assert target.pos.x > start.x  # carries on with its order once the stun ends


def test_shockwave_hits_and_slows_enemies_around() -> None:
    sim, hooker, target = setup()
    far = sim.spawn_hero(DUMMY, team=3, pos=Vec2(20.5, 5.5))
    target.pos = Vec2(5.5, 6.5)
    sim.submit(CastCommand(hooker.id, SHOCKWAVE, hooker.pos))
    sim.step()
    assert target.health == HP - SLAM
    assert target.current_speed() == pytest.approx(DUMMY.move_speed * 0.6)
    assert far.health == HP
    assert hooker.current_speed() == HOOKER.move_speed  # not slowed by its own shockwave


def test_death_clears_statuses() -> None:
    sim, hooker, target = setup()
    target.pos = Vec2(5.5, 6.5)
    target.health = 100
    sim.submit(CastCommand(hooker.id, SHOCKWAVE, hooker.pos))
    sim.step()
    assert target.dead
    assert not target.statuses


def test_attacks_and_casts_are_counted_for_the_client_to_animate() -> None:
    sim, hooker, target = setup()
    sim.submit(CastCommand(hooker.id, OVERDRIVE, hooker.pos))
    sim.step()
    assert (hooker.action, hooker.actions) == (Action.CAST, 1)
    target.pos = Vec2(4.5, 5.5)
    sim.submit(AttackCommand(hooker.id, target.id))
    sim.step()
    assert (hooker.action, hooker.actions) == (Action.ATTACK, 2)
