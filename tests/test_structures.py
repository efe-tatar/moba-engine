"""Team maps and structures: map fields, turret behaviour, team assignment on the server."""

import dataclasses
from pathlib import Path

import pytest
from helpers import make_map

from moba_server.game_server import Address, GameServer
from moba_shared.combat import CastContext, run_effect
from moba_shared.commands import AttackCommand, CastCommand
from moba_shared.constants import PROTOCOL_VERSION
from moba_shared.effects import Damage, Projectile, Visual
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.map_data import MapError, load_map, map_file, parse_map
from moba_shared.protocol import ConnectAccept, ConnectRequest, Snapshot, decode, encode
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)
TURRET = DATA.structures["turret"]
DUMMY = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
RANGE = TURRET.attack.range if TURRET.attack else 0.0
ROWS = ["." * 30] * 6 + ["." * 14 + "oo" + "." * 14] * 2 + ["." * 30] * 6
OPEN = make_map(*ROWS)
TURRET_POS = Vec2(15.0, 7.0)


def setup() -> tuple[Simulation, Unit]:
    sim = Simulation(OPEN, DATA)
    return sim, sim.spawn_structure(TURRET, team=0, pos=TURRET_POS)


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


# --- map format -------------------------------------------------------------------------


def team_map(extra: str) -> str:
    return f'name = "t"\nteams = 2\nlayout = """\n....\n.oo.\n"""\n{extra}'


def test_maps_declare_teams_and_structures() -> None:
    m = parse_map(team_map('[[structures]]\nkind = "turret"\nteam = 1\nx = 2.0\ny = 1.5\n'))
    assert m.teams == 2
    (s,) = m.structures
    assert (s.kind, s.team, s.pos) == ("turret", 1, Vec2(2.0, 1.5))
    assert m.grid.cell(1, 1) is Cell.OBSTACLE
    assert not m.grid.is_walkable(1, 1)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ('name = "t"\nlayout = "..."\n[[structures]]\nkind = "turret"\nteam = 0\nx=1\ny=0.5\n',
         "teams"),
        (team_map('[[structures]]\nkind = "turret"\nteam = 2\nx = 1\ny = 1\n'), "does not exist"),
        (team_map('[[structures]]\nteam = 0\nx = 1\ny = 1\n'), "kind"),
        (team_map('heights = """\n12\n34\n"""\n'), "size"),
        (team_map('heights = """\n1a..\n....\n"""\n'), "digits"),
        ('name = "t"\nteams = 99\nlayout = "."\n', "teams"),
    ],
)  # fmt: skip
def test_bad_team_maps_are_rejected(text: str, error: str) -> None:
    with pytest.raises(MapError, match=error):
        parse_map(text)


def test_visual_layers_are_read_cell_by_cell() -> None:
    m = make_map("..", "..", heights="1.\n.3", materials="pc\n..", decor="..\nL.")
    assert (m.look.level(0, 0), m.look.level(1, 1), m.look.level(1, 0)) == (1, 3, 0)
    assert m.look.material(1, 0) == "c"
    assert m.look.prop(0, 1) == "L"
    assert m.look.level(-1, 5) == 0  # outside the map


def test_the_bridge_map_loads_with_its_turrets() -> None:
    m = load_map(map_file(DATA_DIR, "sky_bridge"))
    assert m.teams == 2
    assert sorted(s.team for s in m.structures) == [0, 0, 1, 1]
    for team in (0, 1):
        assert [s for s in m.spawns if s.team == team]
    for s in m.structures:
        assert m.grid.cell(*m.grid.cell_of(s.pos)) is Cell.OBSTACLE


# --- turrets ----------------------------------------------------------------------------


def test_turret_shoots_the_nearest_enemy_in_range() -> None:
    sim, turret = setup()
    near = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0, 3.5))
    far = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0 + RANGE - 0.5, 7.0))
    run_for(sim, 1.0)
    assert turret.attack_target == near.id
    assert near.health < DUMMY.health
    assert far.health == DUMMY.health


def test_turret_ignores_allies_and_enemies_out_of_range() -> None:
    sim, turret = setup()
    ally = sim.spawn_hero(DUMMY, team=0, pos=Vec2(13.0, 7.0))
    away = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0 + RANGE + 2.0, 7.0))
    run_for(sim, 2.0)
    assert turret.attack_target is None
    assert ally.health == away.health == DUMMY.health
    assert turret.pos == TURRET_POS  # turrets never walk after anything


def test_turret_keeps_its_target_while_it_stays_in_range() -> None:
    sim, turret = setup()
    first = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0, 3.0))
    run_for(sim, 0.2)
    assert turret.attack_target == first.id
    closer = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0, 5.0))
    run_for(sim, 0.5)
    assert turret.attack_target == first.id
    assert closer.health == DUMMY.health


def test_heroes_can_destroy_turrets_and_they_stay_down() -> None:
    sim, turret = setup()
    hero = sim.spawn_hero(DUMMY, team=1, pos=Vec2(15.0, 2.0))
    hero.max_health = hero.health = 1e9  # survives the turret
    sim.submit(AttackCommand(hero.id, turret.id))
    run_for(sim, 60.0)
    assert turret.dead
    assert hero.pos.distance_to(TURRET_POS) <= DUMMY.attack.range + turret.radius + 0.1


def test_skillshots_fly_over_obstacles_and_hit_turrets() -> None:
    sim, turret = setup()
    caster = sim.spawn_hero(DUMMY, team=1, pos=Vec2(8.5, 7.0))
    shot = Projectile(
        speed=20, radius=0.2, range=12, pierce=False, visual=Visual.NONE, on_hit=(Damage(100),)
    )
    run_effect(sim, shot, CastContext(caster.id, 1, caster.pos, TURRET_POS, Vec2(1.0, 0.0)))
    run_for(sim, 0.5)
    assert turret.health == TURRET.health - 100


def test_turrets_cannot_be_stunned_pulled_or_slowed() -> None:
    sim, turret = setup()
    hooker = sim.spawn_hero(DATA.heroes["hooker"], team=1, pos=Vec2(15.0, 2.5))
    hooker.max_health = hooker.health = 1e9
    sim.submit(CastCommand(hooker.id, 0, TURRET_POS))  # the hook
    run_for(sim, 1.5)
    assert turret.pos == TURRET_POS
    assert turret.health < TURRET.health  # the hook still hurts
    assert not turret.stunned(sim.time)
    assert not turret.speed_changes


# --- server -----------------------------------------------------------------------------


def bridge_server() -> GameServer:
    return GameServer("sky_bridge", load_map(map_file(DATA_DIR, "sky_bridge")), DATA)


def join(server: GameServer, addr: Address) -> ConnectAccept:
    (reply,) = server.receive(encode(ConnectRequest(PROTOCOL_VERSION, "p", "yusuf")), addr, 0.0)
    msg = decode(reply[0])
    assert isinstance(msg, ConnectAccept)
    return msg


def test_players_are_split_into_teams_and_spawn_at_their_base() -> None:
    server = bridge_server()
    accepts = [join(server, (f"10.0.0.{i}", 5000)) for i in range(1, 5)]
    teams = [server.sim.units[a.unit_id].team for a in accepts]
    assert teams == [0, 1, 0, 1]
    for a, team in zip(accepts, teams, strict=True):
        x = server.sim.units[a.unit_id].pos.x
        assert (x < 12) if team == 0 else (x > 52)


def test_structures_are_in_snapshots_with_their_kind() -> None:
    server = bridge_server()
    join(server, ("10.0.0.1", 5000))
    snapshot = decode(server.step(0.0)[0][0])
    assert isinstance(snapshot, Snapshot)
    kinds = [DATA.unit_kinds[u.kind - 1] for u in snapshot.units]
    assert kinds.count("turret") == 4
    assert kinds.count("yusuf") == 1


def test_unknown_structures_in_a_map_are_an_error() -> None:
    spawn = "[[spawns]]\nx = 0.5\ny = 0.5\n"
    m = parse_map(team_map(spawn + '[[structures]]\nkind = "nope"\nteam = 0\nx = 2\ny = 1.5\n'))
    with pytest.raises(ValueError, match="nope"):
        GameServer("t", m, DATA)
