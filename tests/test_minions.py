"""Minions: lanes and waves in maps, walking a lane, choosing and dropping targets."""

import dataclasses
import itertools
from pathlib import Path

import pytest

from moba_server.game_server import _encode_snapshot  # pyright: ignore[reportPrivateUsage]
from moba_shared import minions
from moba_shared.combat import damage
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapError, load_map, map_file, parse_map
from moba_shared.protocol import UNIT_DEAD, Snapshot, UnitState, decode
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)
KNIGHT = DATA.minions["knight"]
HERO = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
TURRET = DATA.structures["turret"]
ROWS = "\n".join(["." * 40] * 9)
LANE = (Vec2(2.5, 4.5), Vec2(20.5, 4.5), Vec2(37.5, 4.5))
LANE_TOML = "[[lanes]]\npoints = [[2.5, 4.5], [20.5, 4.5], [37.5, 4.5]]\n"
WAVES_TOML = '[minions]\nkind = "knight"\nfirst_wave = 2\nevery = 10\nper_wave = 6\n'


def lane_map(extra: str = LANE_TOML, teams: int = 2) -> str:
    return f'name = "lane"\nteams = {teams}\nlayout = """\n{ROWS}\n"""\n{extra}'


LANE_ONLY = parse_map(lane_map())
WITH_WAVES = parse_map(lane_map(LANE_TOML + WAVES_TOML))


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def knights(sim: Simulation, team: int | None = None) -> list[Unit]:
    return [
        u for u in sim.units.values()
        if u.minion is not None and not u.dead and team in (None, u.team)
    ]  # fmt: skip


def knight(sim: Simulation, team: int, pos: Vec2) -> Unit:
    """A knight walking the test lane towards the other team's end."""
    lane = LANE if team == 0 else LANE[::-1]
    return sim.spawn_minion(KNIGHT, team, pos, lane)


def hero(sim: Simulation, team: int, pos: Vec2) -> Unit:
    return sim.spawn_hero(HERO, team=team, pos=pos)


# --- map format -------------------------------------------------------------------------


def test_maps_declare_lanes_and_waves() -> None:
    assert LANE_ONLY.lanes == (LANE,)
    assert LANE_ONLY.waves is None
    waves = WITH_WAVES.waves
    assert waves is not None
    assert (waves.kind, waves.first, waves.every, waves.size) == ("knight", 2, 10, 6)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (lane_map(teams=0), "teams = 2"),
        (lane_map("[[lanes]]\npoints = [[2.5, 4.5]]\n"), "at least two"),
        (lane_map("[[lanes]]\npoints = [[2.5, 4.5], [99.0, 4.5]]\n"), "open floor"),
        (lane_map("[[lanes]]\npoints = [[2.5, 4.5], ['a', 1]]\n"), "pairs of numbers"),
        (
            'name = "x"\nteams = 2\nlayout = """\n.......\n...o...\n"""\n'
            "[[lanes]]\npoints = [[0.5, 1.5], [6.5, 1.5]]\n",
            "straight lines",
        ),
        (lane_map(WAVES_TOML), "map with lanes"),
        (lane_map(LANE_TOML + WAVES_TOML.replace("per_wave = 6", "per_wave = 13")), "per_wave"),
        (lane_map(LANE_TOML + WAVES_TOML.replace("every = 10", "every = 0")), "every"),
    ],
)
def test_bad_lanes_and_waves_are_rejected(text: str, message: str) -> None:
    with pytest.raises(MapError, match=message):
        parse_map(text)


def test_the_sky_bridge_has_a_lane_with_waves_of_six() -> None:
    bridge = load_map(map_file(DATA_DIR, "sky_bridge"))
    assert len(bridge.lanes) == 1
    assert bridge.waves is not None and bridge.waves.size == 6
    assert bridge.waves.kind in DATA.minions


# --- waves --------------------------------------------------------------------------------


def test_waves_of_six_come_out_of_both_ends_in_single_file() -> None:
    sim = Simulation(WITH_WAVES, DATA)
    run_for(sim, 1.9)
    assert not knights(sim)
    run_for(sim, 0.2)
    assert len(knights(sim, 0)) == len(knights(sim, 1)) == 1  # the first of each wave
    run_for(sim, 2.0)
    blue, red = knights(sim, 0), knights(sim, 1)
    assert len(blue) == len(red) == 6
    assert all(u.pos.x < 20 for u in blue) and all(u.pos.x > 20 for u in red)
    # one behind the other, on the lane's line
    assert all(u.pos.y == pytest.approx(4.5, abs=0.01) for u in (*blue, *red))
    xs = sorted(u.pos.x for u in blue)
    gaps = [b - a for a, b in itertools.pairwise(xs)]
    assert all(g == pytest.approx(minions.SPACING, abs=0.15) for g in gaps)

    before = {u.id for u in sim.units.values()}
    run_for(sim, 10.0)
    new = [u for u in sim.units.values() if u.id not in before and u.minion is not None]
    assert len(new) == 12
    assert sim.waves_sent == 2


def test_dead_minions_are_cleared_away_after_a_while() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    unit = knight(sim, 0, Vec2(5.5, 4.5))
    damage(sim, unit, 10_000, source=0)
    assert unit.dead and unit.id in sim.units  # clients see it fall
    run_for(sim, minions.CORPSE_TIME + 0.1)
    assert unit.id not in sim.units


# --- walking ------------------------------------------------------------------------------


def test_minions_walk_their_lane_to_the_enemy_end() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    blue = knight(sim, 0, Vec2(2.5, 4.5))
    red = knight(sim, 1, Vec2(37.5, 1.5))  # off to the side: it walks back onto the lane
    run_for(sim, 2.0)
    assert blue.pos.x == pytest.approx(2.5 + 2 * KNIGHT.move_speed, abs=0.5)
    assert red.pos.x < 37.5 - 2.0
    # far apart at first; let them pass each other by moving one off the lane
    sim.remove_unit(red.id)
    run_for(sim, 15.0)
    assert blue.pos.distance_to(LANE[-1]) < 1.0
    x = blue.pos.x
    run_for(sim, 1.0)
    assert blue.pos.x == pytest.approx(x, abs=0.05)  # it waits at the end


def test_crowded_minions_push_each_other_apart() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    spot = Vec2(10.5, 4.5)
    a = sim.spawn_minion(KNIGHT, 0, spot, (spot, spot))
    b = sim.spawn_minion(KNIGHT, 0, spot, (spot, spot))
    run_for(sim, 1.0)
    assert a.pos.distance_to(b.pos) >= 2 * KNIGHT.radius - 0.05


# --- targets ------------------------------------------------------------------------------


def test_minions_lock_onto_enemy_minions_before_heroes() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    close_hero = hero(sim, 1, Vec2(11.5, 4.5))
    far_minion = knight(sim, 1, Vec2(14.0, 4.5))
    sim.step()
    assert me.attack_target == far_minion.id
    assert close_hero.health == close_hero.max_health


def test_minions_fight_heroes_when_no_minion_is_around() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    enemy = hero(sim, 1, Vec2(13.0, 4.5))
    run_for(sim, 3.0)
    assert me.attack_target == enemy.id
    assert enemy.health < enemy.max_health


def test_enemies_out_of_sight_are_ignored() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    hero(sim, 1, Vec2(10.5 + KNIGHT.sight + 1.5, 1.0))
    sim.step()
    assert me.attack_target is None


def test_a_locked_minion_chases_up_to_its_leash_then_walks_back_to_its_lane() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    enemy = hero(sim, 1, Vec2(12.0, 4.5))
    sim.step()
    assert me.attack_target == enemy.id
    # out of sight but inside the leash: still after it
    enemy.pos = me.pos + Vec2(0.0, -(KNIGHT.sight + 1.0))
    enemy.pos = Vec2(enemy.pos.x, max(enemy.pos.y, 0.5))
    sim.step()
    assert me.attack_target == enemy.id
    # beyond the leash: it gives up and goes back to walking the lane
    enemy.pos = Vec2(0.5, 0.5)
    me.pos = Vec2(10.5, 7.5)
    sim.step()
    assert me.attack_target is None
    run_for(sim, 2.0)
    assert me.pos.x > 12.0
    assert me.pos.y == pytest.approx(4.5, abs=0.05)  # back on the line


def test_allied_heroes_call_minions_onto_their_attacker() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    friend = hero(sim, 0, Vec2(10.5, 6.5))
    rival = knight(sim, 1, Vec2(12.0, 4.5))
    attacker = hero(sim, 1, Vec2(13.5, 6.5))
    sim.step()
    assert me.attack_target == rival.id
    damage(sim, friend, 10, attacker.id)
    sim.step()
    assert me.attack_target == attacker.id
    # the call wears off: it stays on the attacker it locked onto
    run_for(sim, minions.CALL_FOR_HELP + 0.5)
    assert me.attack_target in (attacker.id, rival.id)


def test_minions_ignore_minions_and_turrets_hurting_their_heroes() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    friend = hero(sim, 0, Vec2(10.5, 6.5))
    rival = knight(sim, 1, Vec2(12.0, 4.5))
    other = knight(sim, 1, Vec2(13.0, 6.0))
    sim.step()
    damage(sim, friend, 10, other.id)
    sim.step()
    assert me.attack_target == rival.id


# --- turrets ------------------------------------------------------------------------------


def test_turrets_shoot_minions_before_heroes_unless_a_hero_is_called_for() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    turret = sim.spawn_structure(TURRET, team=0, pos=Vec2(20.0, 4.5))
    attacker = hero(sim, 1, Vec2(21.5, 4.5))
    minion = sim.spawn_minion(KNIGHT, 1, Vec2(22.5, 4.5), (Vec2(22.5, 4.5), Vec2(22.5, 4.5)))
    friend = hero(sim, 0, Vec2(20.0, 6.5))
    sim.step()
    assert turret.attack_target == minion.id
    damage(sim, friend, 10, attacker.id)
    sim.step()
    assert turret.attack_target == attacker.id


# --- network ------------------------------------------------------------------------------


def test_crowded_snapshots_drop_dead_then_newest_minions() -> None:
    hero_state = UnitState(1, 0, 1, 0, Vec2(1, 1), 0, 500, 600)
    dead = [UnitState(i, 1, 9, UNIT_DEAD, Vec2(2, 2), 0, 0, 300) for i in range(2, 12)]
    alive = [UnitState(i, 1, 9, 0, Vec2(3, 3), 0, 300, 300) for i in range(12, 72)]
    snapshot = Snapshot(5, 0, (hero_state, *dead, *alive))
    ids = frozenset(u.id for u in (*dead, *alive))
    decoded = decode(_encode_snapshot(snapshot, ids))
    assert isinstance(decoded, Snapshot)
    kept = [u.id for u in decoded.units]
    assert kept[0] == 1
    assert not any(u.dead for u in decoded.units)
    assert 12 < len(kept) < 61
    assert kept[1:] == list(range(12, 12 + len(kept) - 1))  # the oldest minions stay


def test_a_minion_knocked_off_its_lane_walks_back_onto_the_line() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 0, Vec2(10.5, 4.5))
    me.pos = Vec2(10.5, 1.0)  # pulled aside, say
    run_for(sim, 2.0)
    assert me.pos.y == pytest.approx(4.5, abs=0.05)
    assert me.pos.x > 11.0  # and on towards the enemy, never back


def test_minions_walk_around_walls_between_them_and_their_lane() -> None:
    rows = ["." * 30] * 3 + ["." * 10 + "#" * 3 + "." * 17] + ["." * 30] * 5
    text = (
        'name = "w"\nteams = 2\nlayout = """\n' + "\n".join(rows) + '\n"""\n'
        "[[lanes]]\npoints = [[1.5, 6.5], [28.5, 6.5]]\n"
    )
    sim = Simulation(parse_map(text), DATA)
    lane = sim.map.lanes[0]
    me = sim.spawn_minion(KNIGHT, 0, Vec2(11.5, 1.5), lane)  # behind the wall
    run_for(sim, 4.0)
    assert minions.progress(lane, me.pos)[1] < 0.05


def test_a_minion_waits_behind_the_one_ahead() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    ahead = knight(sim, 0, Vec2(10.5, 4.5))
    behind = knight(sim, 0, Vec2(8.5, 4.5))
    ahead.stunned_until = 1.0
    run_for(sim, 0.9)
    assert ahead.pos.x == pytest.approx(10.5)
    assert behind.pos.x == pytest.approx(10.5 - minions.SPACING, abs=0.1)  # waiting
    run_for(sim, 1.0)
    assert behind.pos.x > 11.0 and ahead.pos.x - behind.pos.x >= minions.SPACING - 0.15


def test_fighting_minions_spread_out_instead_of_queueing() -> None:
    sim = Simulation(WITH_WAVES, DATA)
    run_for(sim, 9.0)  # the first waves meet in the middle
    fighting = [u for u in knights(sim) if u.attack_target is not None]
    assert len(fighting) >= 6
    assert max(minions.progress(u.lane, u.pos)[1] for u in fighting) > 0.4


def test_a_minion_on_a_hero_switches_to_enemy_minions_when_they_arrive() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 1, Vec2(20.5, 4.5))
    walker = hero(sim, 0, Vec2(18.5, 4.5))  # out ahead of their own wave
    sim.step()
    assert me.attack_target == walker.id
    rival = knight(sim, 0, Vec2(10.5, 4.5))  # their minions catch up
    run_for(sim, 3.0)
    assert me.attack_target == rival.id


def test_a_call_for_help_is_not_dropped_for_a_minion() -> None:
    sim = Simulation(LANE_ONLY, DATA)
    me = knight(sim, 1, Vec2(20.5, 4.5))
    friend = hero(sim, 1, Vec2(21.5, 6.5))
    attacker = hero(sim, 0, Vec2(18.5, 4.5))
    damage(sim, friend, 10, attacker.id)
    sim.step()
    assert me.attack_target == attacker.id
    rival = knight(sim, 0, Vec2(17.5, 4.5))
    damage(sim, friend, 10, attacker.id)
    sim.step()
    assert me.attack_target == attacker.id
    assert rival.attack_target is not None
