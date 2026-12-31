"""Training dummies: they take hits and crowd control like a hero, but never die, never move
on their own, and heal up and go home once left alone."""

from pathlib import Path

import pytest
from helpers import make_map

from moba_server.game_server import GameServer
from moba_shared.combat import CastContext, damage, run_effect
from moba_shared.commands import AttackCommand
from moba_shared.effects import Pull, Stun
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapError, load_map, map_file, parse_map
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)
DUMMY = DATA.dummies["dummy"]
OPEN = make_map(*["." * 20] * 8)
HOME = Vec2(10.5, 4.5)


def setup() -> tuple[Simulation, Unit]:
    sim = Simulation(OPEN, DATA)
    return sim, sim.spawn_dummy(DUMMY, team=1, pos=HOME)


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def test_a_dummy_is_its_own_kind_of_unit() -> None:
    assert DUMMY.name == "Training Dummy"
    assert DATA.unit_kinds[-1] == "dummy"
    _, dummy = setup()
    assert (dummy.dummy, dummy.hero, dummy.structure) == ("dummy", None, None)
    assert dummy.health == dummy.max_health == DUMMY.health
    assert dummy.attack is None


def test_a_dummy_cannot_die() -> None:
    sim, dummy = setup()
    damage(sim, dummy, 100_000, source=99)
    assert not dummy.dead
    assert dummy.health == 1.0
    assert not sim.deaths


def test_heroes_can_beat_on_an_enemy_dummy() -> None:
    sim, dummy = setup()
    hero = sim.spawn_hero(DATA.heroes["hooker"], team=0, pos=Vec2(9.5, 4.5))
    sim.submit(AttackCommand(hero.id, dummy.id))
    run_for(sim, 2.0)
    assert dummy.health < dummy.max_health
    assert dummy.pos == HOME  # it does not walk away


def test_a_dummy_heals_up_once_left_alone() -> None:
    sim, dummy = setup()
    damage(sim, dummy, 500, source=99)
    run_for(sim, DUMMY.reset_after - 0.5)
    assert dummy.health == DUMMY.health - 500
    run_for(sim, 1.0)
    assert dummy.health == dummy.max_health


def test_a_dummy_can_be_stunned_and_pulled_and_goes_home_after() -> None:
    sim, dummy = setup()
    caster = sim.spawn_hero(DATA.heroes["hooker"], team=0, pos=Vec2(3.5, 4.5))
    ctx = CastContext(caster.id, 0, caster.pos, HOME, Vec2(1.0, 0.0), target=dummy.id)
    run_effect(sim, Stun(1.0), ctx)
    assert dummy.stunned(sim.time)
    run_effect(sim, Pull(speed=20.0), ctx)
    run_for(sim, 1.0)
    moved = dummy.pos
    assert moved.distance_to(HOME) > 3  # dragged over to the caster
    run_for(sim, DUMMY.reset_after - 0.5)
    assert dummy.pos == moved  # still being left alone
    run_for(sim, 1.0)
    assert dummy.pos == HOME


def test_turrets_ignore_dummies() -> None:
    rows = ["." * 20] * 3 + ["." * 9 + "oo" + "." * 9] * 2 + ["." * 20] * 3
    sim = Simulation(make_map(*rows), DATA)
    turret = sim.spawn_structure(DATA.structures["turret"], team=0, pos=Vec2(10.0, 4.0))
    sim.spawn_dummy(DUMMY, team=1, pos=Vec2(13.5, 4.0))
    run_for(sim, 0.5)
    assert turret.attack_target is None


def test_maps_place_dummies_for_a_team() -> None:
    text = 'name = "t"\nteams = 2\nlayout = """\n....\n"""\n'
    m = parse_map(text + '[[dummies]]\nkind = "dummy"\nteam = 1\nx = 1.5\ny = 0.5\n')
    (d,) = m.dummies
    assert (d.kind, d.team, d.pos) == ("dummy", 1, Vec2(1.5, 0.5))
    with pytest.raises(MapError, match="team"):
        parse_map(
            text.replace("teams = 2", "teams = 0") + '[[dummies]]\nkind = "dummy"\nx = 1\ny = 0'
        )


def test_the_training_map_has_an_ally_and_an_enemy_dummy() -> None:
    server = GameServer("training", load_map(map_file(DATA_DIR, "training")), DATA)
    dummies = [u for u in server.sim.units.values() if u.dummy is not None]
    assert sorted(u.team for u in dummies) == [0, 1]
    kinds = {server._kind_index(u) for u in dummies}  # pyright: ignore[reportPrivateUsage]
    assert kinds == {DATA.unit_kinds.index("dummy") + 1}
