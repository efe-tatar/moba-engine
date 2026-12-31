import dataclasses
import math
from pathlib import Path

import pytest
from helpers import first_effect, make_map

from moba_shared.commands import AttackCommand, CastCommand, MoveCommand
from moba_shared.effects import Damage, DamageOverTime
from moba_shared.game_data import GameData, HeroDef, load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData
from moba_shared.simulation import Simulation
from moba_shared.units import EventKind, Unit

DATA = load_game_data(Path(__file__).parent.parent / "data")
# Yusuf without regeneration, so damage numbers are exact.
YUSUF = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
OPEN = make_map(*["." * 30] * 12)
HP = YUSUF.health
SPIT = first_effect(DATA.abilities["yusuf_fire_spit"], Damage).amount
BURN = first_effect(DATA.abilities["yusuf_fire_spit"], DamageOverTime)
SCORCH = first_effect(DATA.abilities["yusuf_scorch"], Damage).amount
EMBERS = first_effect(DATA.abilities["yusuf_ember_rain"], Damage).amount
Q, W, E, R = range(4)


START = Vec2(2.5, 5.5)


def setup(
    map_data: MapData = OPEN,
    pos: Vec2 = START,
    hero: HeroDef = YUSUF,
    data: GameData = DATA,
) -> tuple[Simulation, Unit]:
    sim = Simulation(map_data, data)
    return sim, sim.spawn_hero(hero, team=1, pos=pos)


def enemy(sim: Simulation, x: float, y: float = 5.5, team: int = 2) -> Unit:
    return sim.spawn_hero(YUSUF, team=team, pos=Vec2(x, y))


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def mana(unit: Unit) -> float:
    pool = unit.pool("mana")
    assert pool is not None
    return pool.value


# --- Abilities ----------------------------------------------------------------------------


def test_fire_spit_hits_and_burns() -> None:
    sim, me = setup()
    target = enemy(sim, 8.5)
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    run_for(sim, 1.0)
    assert target.health == pytest.approx(
        HP - SPIT - BURN.amount / BURN.duration * (1.0 - 0.4), abs=3
    )  # burning
    run_for(sim, 4.0)
    assert target.health == pytest.approx(HP - SPIT - BURN.amount, abs=0.01)
    assert mana(me) == pytest.approx(400 - 40 + 5 * 5.0, abs=0.2)


def test_cooldown_and_cost_are_enforced() -> None:
    sim, me = setup()
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    sim.step()
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    sim.step()
    assert len(sim.projectiles) == 1  # second cast refused: on cooldown

    pool = me.pool("mana")
    assert pool is not None
    pool.value = 10
    run_for(sim, 6.0)
    pool.value = 10
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    sim.step()
    assert not sim.projectiles  # not enough mana


def test_projectile_stops_at_the_first_enemy_and_ignores_allies() -> None:
    sim, me = setup()
    ally = enemy(sim, 5.5, team=1)
    first, second = enemy(sim, 8.5), enemy(sim, 10.5)
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    run_for(sim, 1.0)
    assert ally.health == HP
    assert first.health < HP
    assert second.health == HP


def test_walls_stop_projectiles() -> None:
    sim, me = setup(make_map("." * 12, "." * 5 + "#" + "." * 6, "." * 12), Vec2(1.5, 1.5))
    target = sim.spawn_hero(YUSUF, team=2, pos=Vec2(9.5, 1.5))
    sim.submit(CastCommand(me.id, Q, Vec2(11.5, 1.5)))
    run_for(sim, 1.0)
    assert target.health == HP


def test_scorch_hits_in_front_only() -> None:
    sim, me = setup()
    me.pos = Vec2(10.5, 5.5)
    front, behind, side = enemy(sim, 12.5), enemy(sim, 8.5), enemy(sim, 10.5, 8.0)
    sim.submit(CastCommand(me.id, W, Vec2(15.5, 5.5)))
    sim.step()
    assert front.health == HP - SCORCH
    assert behind.health == HP
    assert side.health == HP
    assert any(e.kind is EventKind.BURST for e in sim.events)


def test_hop_dashes_up_to_its_range() -> None:
    sim, me = setup()
    sim.submit(CastCommand(me.id, E, Vec2(20.5, 5.5)))
    run_for(sim, 1.0)
    assert me.pos.x == pytest.approx(2.5 + 4, abs=0.01)


def test_hop_stops_at_walls() -> None:
    sim, me = setup(make_map("." * 10, "....#.....", "." * 10), Vec2(1.5, 1.5))
    sim.submit(CastCommand(me.id, E, Vec2(8.5, 1.5)))
    run_for(sim, 1.0)
    assert me.pos.x < 4.0 - me.radius + 0.01
    assert sim.map.grid.circle_clear(me.pos, me.radius)


def test_move_order_during_hop_is_resumed_after_it() -> None:
    sim, me = setup()
    sim.submit(CastCommand(me.id, E, Vec2(20.5, 5.5)))
    sim.step()
    sim.submit(MoveCommand(me.id, Vec2(6.5, 9.5)))
    run_for(sim, 4.0)
    assert me.pos == Vec2(6.5, 9.5)


def test_ember_rain_lands_after_a_delay() -> None:
    sim, me = setup()
    target = enemy(sim, 9.0)
    sim.submit(CastCommand(me.id, R, Vec2(9.0, 5.5)))
    sim.step()
    assert any(e.kind is EventKind.WARNING for e in sim.events)
    run_for(sim, 0.9)
    assert target.health == HP
    run_for(sim, 0.2)
    assert target.health == HP - EMBERS


# --- Basic attacks, death, respawn ----------------------------------------------------------


def test_basic_attack_chases_then_hits_at_attack_speed() -> None:
    sim, me = setup()
    target = enemy(sim, 15.5)
    sim.submit(AttackCommand(me.id, target.id))
    run_for(sim, 1.0)
    assert me.pos.x > 2.5  # walked towards it
    run_for(sim, 6.0)
    assert me.pos.distance_to(target.pos) <= YUSUF.attack.range + target.radius + 0.01
    hits = round((HP - target.health) / YUSUF.attack.damage)
    assert 4 <= hits <= 6


def test_moving_cancels_attacking() -> None:
    sim, me = setup()
    target = enemy(sim, 5.5)
    sim.submit(AttackCommand(me.id, target.id))
    sim.step()
    sim.submit(MoveCommand(me.id, Vec2(2.5, 10.5)))
    run_for(sim, 3.0)
    assert target.health == HP


def test_cannot_attack_allies_or_self() -> None:
    sim, me = setup()
    ally = enemy(sim, 4.5, team=1)
    sim.submit(AttackCommand(me.id, ally.id))
    sim.submit(AttackCommand(me.id, me.id))
    run_for(sim, 2.0)
    assert ally.health == HP
    assert me.health == HP


def test_death_and_respawn() -> None:
    sim, me = setup()
    target = enemy(sim, 4.5)
    target.health = 50
    sim.submit(AttackCommand(me.id, target.id))
    died: list[tuple[int, int]] = []
    for _ in range(60):
        sim.step()
        died += sim.deaths
    assert died == [(target.id, me.id)]
    assert target.dead
    assert me.attack_target is None  # stops attacking a dead unit

    sim.submit(AttackCommand(me.id, target.id))
    sim.step()
    assert me.attack_target is None or sim.living(me.attack_target) is None

    sim.respawn(target.id, Vec2(20.5, 5.5))
    assert not target.dead
    assert target.health == HP
    assert target.pos == Vec2(20.5, 5.5)


def test_dead_units_cannot_cast() -> None:
    sim, me = setup()
    me.health = 0
    me.dead = True
    sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
    sim.step()
    assert not sim.projectiles


def test_combat_is_deterministic() -> None:
    def play() -> list[float]:
        sim, me = setup()
        a, b = enemy(sim, 7.5), enemy(sim, 9.5, 7.5)
        sim.submit(CastCommand(me.id, Q, Vec2(20.5, 5.5)))
        sim.submit(CastCommand(me.id, R, Vec2(8.5, 6.5)))
        sim.submit(AttackCommand(a.id, me.id))
        run_for(sim, 4.0)
        return [me.health, a.health, b.health, me.pos.x, math.fsum(u.facing for u in (me, a, b))]

    assert play() == play()
