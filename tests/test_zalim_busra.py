"""Zalim Büşra's kit, and what it is built from: the orb, zones, shields, pulls to a centre."""

import dataclasses
from pathlib import Path

import pytest
from helpers import first_effect, make_map

from moba_shared.commands import CastCommand, MoveCommand
from moba_shared.data_reader import DataError, Table
from moba_shared.effects import ApplyStatus, Damage, Visual, Zone, parse_effect
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

DATA = load_game_data(Path(__file__).parent.parent / "data")
BUSRA = dataclasses.replace(DATA.heroes["zalim_busra"], health_regen=0.0)
DUMMY = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
HP = DUMMY.health
RIPPLE_DAMAGE = first_effect(DATA.abilities["zalim_busra_ripple"], Damage).amount
IMPLOSION_DAMAGE = first_effect(DATA.abilities["zalim_busra_implosion"], Damage).amount
SHIELD = first_effect(DATA.abilities["zalim_busra_guard"], ApplyStatus).status.shield
OPEN = make_map(*["." * 30] * 14)
FLING, RIPPLE, GUARD, IMPLOSION = range(4)


def setup() -> tuple[Simulation, Unit, Unit, Unit]:
    """Büşra, an ally next to her and an enemy further off."""
    sim = Simulation(OPEN, DATA)
    busra = sim.spawn_hero(BUSRA, team=1, pos=Vec2(3.5, 6.5))
    ally = sim.spawn_hero(DUMMY, team=1, pos=Vec2(6.5, 6.5))
    enemy = sim.spawn_hero(DUMMY, team=2, pos=Vec2(10.5, 6.5))
    return sim, busra, ally, enemy


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def orb_pos(unit: Unit) -> Vec2:
    assert unit.orb is not None
    return unit.orb.pos


# --- the orb --------------------------------------------------------------------------------


def test_the_orb_starts_on_her_and_follows_her() -> None:
    sim, busra, _, _ = setup()
    assert busra.orb is not None and busra.orb.attached == busra.id
    sim.submit(MoveCommand(busra.id, Vec2(3.5, 11.5)))
    run_for(sim, 0.5)
    assert orb_pos(busra) == busra.pos
    assert DATA.heroes["yusuf"].orb is None


def test_fling_sends_the_orb_to_a_spot_where_it_stays() -> None:
    sim, busra, _, _ = setup()
    spot = Vec2(9.5, 3.5)
    sim.submit(CastCommand(busra.id, FLING, spot))
    run_for(sim, 0.2)
    assert 0 < orb_pos(busra).distance_to(busra.pos) < spot.distance_to(busra.pos)  # flying
    run_for(sim, 1.0)
    assert orb_pos(busra).distance_to(spot) < 1e-9
    sim.submit(MoveCommand(busra.id, Vec2(1.5, 8.5)))
    run_for(sim, 1.0)
    assert orb_pos(busra).distance_to(spot) < 1e-9  # it does not follow her any more


def test_fling_is_limited_to_its_range() -> None:
    sim, busra, _, _ = setup()
    sim.submit(CastCommand(busra.id, FLING, Vec2(29.5, 6.5)))
    run_for(sim, 2.0)
    assert orb_pos(busra).distance_to(busra.pos) == pytest.approx(8.5)


def test_the_orb_comes_back_when_she_walks_away() -> None:
    sim, busra, _, _ = setup()
    sim.submit(CastCommand(busra.id, FLING, Vec2(3.5, 1.5)))
    run_for(sim, 1.0)
    sim.submit(MoveCommand(busra.id, Vec2(28.5, 12.5)))
    run_for(sim, 9.0)
    assert busra.orb is not None and busra.orb.attached == busra.id
    assert orb_pos(busra) == busra.pos


def test_the_orb_returns_with_her_after_death() -> None:
    sim, busra, _, _ = setup()
    sim.submit(CastCommand(busra.id, FLING, Vec2(9.5, 6.5)))
    run_for(sim, 1.0)
    busra.health = 1
    from moba_shared.combat import damage  # noqa: PLC0415

    damage(sim, busra, 10, source=0)
    sim.respawn(busra.id, Vec2(2.5, 2.5))
    assert orb_pos(busra) == Vec2(2.5, 2.5)
    assert busra.orb is not None and busra.orb.attached == busra.id


# --- W: ripple ------------------------------------------------------------------------------


def test_ripple_hits_around_the_orb_not_around_her() -> None:
    sim, busra, _, enemy = setup()
    sim.submit(CastCommand(busra.id, FLING, enemy.pos))
    run_for(sim, 1.0)
    sim.submit(CastCommand(busra.id, RIPPLE, busra.pos))
    sim.step()
    assert enemy.health == HP - RIPPLE_DAMAGE


def test_ripple_leaves_a_zone_that_hastes_allies_and_slows_enemies() -> None:
    sim, busra, ally, enemy = setup()
    sim.submit(CastCommand(busra.id, FLING, Vec2(8.5, 6.5)))  # between the ally and the enemy
    run_for(sim, 1.0)
    sim.submit(CastCommand(busra.id, RIPPLE, busra.pos))
    run_for(sim, 0.5)
    assert ally.current_speed() == pytest.approx(ally.speed * 1.35)
    assert enemy.current_speed() == pytest.approx(enemy.speed * 0.7)
    assert busra.current_speed() == busra.speed  # she stands outside it
    run_for(sim, 3.0)
    assert sim.zones == []
    assert ally.current_speed() == ally.speed
    assert enemy.current_speed() == enemy.speed


# --- E: guard -------------------------------------------------------------------------------


def test_guard_sends_the_orb_to_the_ally_under_the_cursor_and_shields_them() -> None:
    sim, busra, ally, _ = setup()
    sim.submit(CastCommand(busra.id, GUARD, ally.pos + Vec2(0.4, 0.3)))
    sim.step()
    assert ally.shield() == SHIELD
    run_for(sim, 0.5)
    assert busra.orb is not None and busra.orb.attached == ally.id
    sim.submit(MoveCommand(ally.id, Vec2(8.5, 11.5)))
    run_for(sim, 1.0)
    assert orb_pos(busra) == ally.pos  # it rides along


def test_guard_on_empty_ground_shields_herself() -> None:
    sim, busra, ally, _ = setup()
    sim.submit(CastCommand(busra.id, FLING, Vec2(9.5, 2.5)))
    run_for(sim, 1.0)
    sim.submit(CastCommand(busra.id, GUARD, Vec2(3.5, 12.5)))
    run_for(sim, 1.5)
    assert busra.shield() == SHIELD and ally.shield() == 0
    assert busra.orb is not None and busra.orb.attached == busra.id


def test_guard_never_picks_an_enemy() -> None:
    sim, busra, _, enemy = setup()
    sim.submit(CastCommand(busra.id, GUARD, enemy.pos))  # out of range: lands short anyway
    enemy.pos = Vec2(9.0, 6.5)
    sim.step()
    assert enemy.shield() == 0 and busra.shield() == SHIELD


def test_shields_soak_damage_first_and_wear_off() -> None:
    sim, busra, ally, enemy = setup()
    sim.submit(CastCommand(busra.id, GUARD, ally.pos))
    sim.step()
    from moba_shared.combat import damage  # noqa: PLC0415

    damage(sim, ally, 100, enemy.id)
    assert (ally.health, ally.shield()) == (HP, SHIELD - 100)
    damage(sim, ally, 100, enemy.id)
    assert (ally.health, ally.shield()) == (HP + SHIELD - 200, 0)
    sim.submit(CastCommand(busra.id, GUARD, ally.pos))
    run_for(sim, 10.0)  # wait for the cooldown...
    sim.submit(CastCommand(busra.id, GUARD, ally.pos))
    sim.step()
    assert ally.shield() == SHIELD
    run_for(sim, 3.1)
    assert ally.shield() == 0


def test_the_orb_leaves_an_ally_who_dies() -> None:
    sim, busra, ally, enemy = setup()
    sim.submit(CastCommand(busra.id, GUARD, ally.pos))
    run_for(sim, 0.5)
    from moba_shared.combat import damage  # noqa: PLC0415

    damage(sim, ally, 10_000, enemy.id)
    run_for(sim, 1.0)
    assert busra.orb is not None and busra.orb.attached == busra.id


# --- R: implosion ---------------------------------------------------------------------------


def test_implosion_damages_and_drags_enemies_to_the_orb() -> None:
    sim, busra, _, enemy = setup()
    center = enemy.pos + Vec2(0.5, 1.0)  # within Fling's range
    sim.submit(CastCommand(busra.id, FLING, center))
    run_for(sim, 1.0)
    sim.submit(CastCommand(busra.id, IMPLOSION, busra.pos))
    run_for(sim, 1.0)
    assert enemy.health == HP - IMPLOSION_DAMAGE
    assert enemy.pos.distance_to(center) < 0.05
    assert not enemy.forced  # the drag is over


def test_implosion_leaves_enemies_outside_alone() -> None:
    sim, busra, _, enemy = setup()
    sim.submit(CastCommand(busra.id, IMPLOSION, busra.pos))  # orb on her, enemy 7 cells off
    run_for(sim, 1.0)
    assert enemy.health == HP


# --- data -----------------------------------------------------------------------------------


def test_zone_and_pull_files_are_checked() -> None:
    zone = parse_effect(Table({"type": "zone", "radius": 2, "duration": 1, "at": "orb"}, "z"))
    assert isinstance(zone, Zone) and zone.at == "orb" and zone.allies == ()
    with pytest.raises(DataError):
        parse_effect(Table({"type": "pull", "speed": 5, "toward": "moon"}, "p"))
    with pytest.raises(DataError):
        parse_effect(Table({"type": "area", "radius": 2, "at": "nowhere"}, "a"))


# --- over the network -----------------------------------------------------------------------


def test_the_server_sends_the_orb_and_shields() -> None:
    from moba_server.game_server import GameServer  # noqa: PLC0415
    from moba_shared.constants import PROTOCOL_VERSION  # noqa: PLC0415
    from moba_shared.map_data import load_map, map_file  # noqa: PLC0415
    from moba_shared.protocol import (  # noqa: PLC0415
        ORB_ID_BASE,
        ConnectAccept,
        ConnectRequest,
        Snapshot,
        decode,
        encode,
    )

    data_dir = Path(__file__).parent.parent / "data"
    server = GameServer("test_arena", load_map(map_file(data_dir, "test_arena")), DATA)
    addr = ("10.0.0.1", 5000)
    (reply,) = server.receive(encode(ConnectRequest(PROTOCOL_VERSION, "B", "zalim_busra")), addr, 0)
    accept = decode(reply[0])
    assert isinstance(accept, ConnectAccept)
    me = server.sim.units[accept.unit_id]
    sim = server.sim
    sim.submit(CastCommand(me.id, GUARD, me.pos))
    snapshots = [decode(d) for d, to in server.step(0.0) if to == addr]
    snapshot = next(s for s in snapshots if isinstance(s, Snapshot))
    (orb,) = [p for p in snapshot.projectiles if p.id == ORB_ID_BASE + me.id]
    assert orb.owner == me.id and orb.pos == me.pos
    assert orb.visual == Visual.ORB_HELD  # stuck to her, so drawn circling her
    (mine,) = [u for u in snapshot.units if u.id == me.id]
    assert mine.shield == SHIELD
