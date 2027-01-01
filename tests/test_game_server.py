from pathlib import Path

import pytest

from moba_server.game_server import RESPAWN_TIME, Address, GameServer, _encode_snapshot  # pyright: ignore[reportPrivateUsage]
from moba_shared.constants import PROTOCOL_VERSION
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import load_map, map_file
from moba_shared.protocol import (
    AttackMoveOrder,
    CastOrder,
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    Message,
    MoveOrder,
    ProjectileState,
    Scoreboard,
    Snapshot,
    UnitState,
    decode,
    encode,
)
from moba_shared.units import DamageOverTimeStatus

DATA = Path(__file__).parent.parent / "data"
ALICE: Address = ("10.0.0.1", 5000)
BOB: Address = ("10.0.0.2", 5000)


@pytest.fixture
def server() -> GameServer:
    return GameServer(
        "test_arena", load_map(map_file(DATA, "test_arena")), load_game_data(DATA), max_players=2
    )


def send(server: GameServer, addr: Address, msg: Message, now: float = 0.0) -> list[Message]:
    return [decode(data) for data, _ in server.receive(encode(msg), addr, now)]


def connect(server: GameServer, addr: Address, name: str = "") -> ConnectAccept:
    (reply,) = send(server, addr, ConnectRequest(PROTOCOL_VERSION, name, "yusuf"))
    assert isinstance(reply, ConnectAccept)
    return reply


def snapshots_for(server: GameServer, addr: Address, now: float = 0.0) -> list[Snapshot]:
    out = [decode(data) for data, to in server.step(now) if to == addr]
    return [m for m in out if isinstance(m, Snapshot)]


def test_connect_spawns_a_hero(server: GameServer) -> None:
    accept = connect(server, ALICE, "Alice")
    assert accept.map_id == "test_arena"
    assert accept.data_hash == server.data.content_hash
    assert accept.unit_id in server.sim.units
    assert server.clients[ALICE].name == "Alice"
    (snap,) = snapshots_for(server, ALICE)
    assert [u.id for u in snap.units] == [accept.unit_id]


def test_retried_connect_gets_the_same_answer(server: GameServer) -> None:
    assert connect(server, ALICE) == connect(server, ALICE)
    assert len(server.sim.units) == 1


def test_wrong_protocol_version_is_refused(server: GameServer) -> None:
    (reply,) = send(server, ALICE, ConnectRequest(PROTOCOL_VERSION + 1, "x", ""))
    assert isinstance(reply, ConnectReject)
    assert "version" in reply.reason
    assert not server.clients


def test_full_server_refuses(server: GameServer) -> None:
    connect(server, ALICE)
    connect(server, BOB)
    (reply,) = send(server, ("10.0.0.3", 1), ConnectRequest(PROTOCOL_VERSION, "x", ""))
    assert reply == ConnectReject("server is full")


def test_names_are_cleaned(server: GameServer) -> None:
    connect(server, ALICE, "  \x00\x1bEvil\nName that is far too long  ")
    connect(server, BOB, "   ")
    assert server.clients[ALICE].name == "EvilName that is"
    assert server.clients[BOB].name == "Player 2"


def test_move_order_moves_the_hero(server: GameServer) -> None:
    accept = connect(server, ALICE)
    start = server.sim.units[accept.unit_id].pos
    send(server, ALICE, ClientInput(0, 1, (MoveOrder(start + Vec2(3, 0)),)))
    snaps = [snapshots_for(server, ALICE)[0] for _ in range(30)]
    assert snaps[-1].last_order_seq == 1
    assert snaps[-1].units[0].pos == start + Vec2(3, 0)


def test_resent_orders_are_applied_once(server: GameServer) -> None:
    accept = connect(server, ALICE)
    start = server.sim.units[accept.unit_id].pos
    a, b = MoveOrder(start + Vec2(3, 0)), MoveOrder(start + Vec2(0, 2))
    send(server, ALICE, ClientInput(0, 1, (a,)))
    for _ in range(40):
        server.step(0.0)
    # The client never saw the ack for order 1, so it sends it again together with order 2.
    send(server, ALICE, ClientInput(0, 1, (a, b)))
    for _ in range(40):
        server.step(0.0)
    assert server.sim.units[accept.unit_id].pos == start + Vec2(0, 2)
    assert server.clients[ALICE].last_order_seq == 2


def test_input_from_strangers_is_ignored(server: GameServer) -> None:
    accept = connect(server, ALICE)
    start = server.sim.units[accept.unit_id].pos
    send(server, BOB, ClientInput(0, 1, (MoveOrder(Vec2(5.5, 5.5)),)))
    server.step(0.0)
    assert server.sim.units[accept.unit_id].pos == start


def test_garbage_is_ignored(server: GameServer) -> None:
    assert server.receive(b"\x00\x01garbage", ALICE, 0.0) == []
    assert server.receive(b"", ALICE, 0.0) == []


def test_disconnect_removes_the_hero(server: GameServer) -> None:
    accept = connect(server, ALICE)
    send(server, ALICE, Disconnect("quit"))
    assert not server.clients
    assert accept.unit_id not in server.sim.units


def test_silent_clients_time_out(server: GameServer) -> None:
    connect(server, ALICE)
    connect(server, BOB)
    send(server, BOB, ClientInput(0, 1, ()), now=4.0)  # Bob keeps talking
    out = [(decode(d), to) for d, to in server.step(now=6.0)]
    assert (Disconnect("timed out"), ALICE) in out
    assert list(server.clients) == [BOB]
    assert len(server.sim.units) == 1


# --- Combat through the server --------------------------------------------------------------


def test_snapshot_has_health_resources_and_own_abilities(server: GameServer) -> None:
    accept = connect(server, ALICE)
    (snap,) = snapshots_for(server, ALICE)
    (unit,) = snap.units
    data = server.data
    assert data.unit_kinds[unit.kind - 1] == "yusuf"
    hp = data.heroes["yusuf"].health
    assert (unit.health, unit.max_health) == (hp, hp)
    assert [data.resource_ids[r.resource] for r in unit.resources] == ["mana"]
    abilities = [data.ability_ids[a.ability] for a in snap.me.abilities]
    assert abilities == list(data.heroes["yusuf"].abilities)
    assert accept.unit_id == unit.id


def test_cast_order_uses_the_ability_and_reports_the_cooldown(server: GameServer) -> None:
    connect(server, ALICE)
    send(server, ALICE, ClientInput(0, 1, (CastOrder(0, Vec2(20.5, 2.5)),)))
    (snap,) = snapshots_for(server, ALICE)
    assert snap.projectiles
    cooldown = server.data.abilities["yusuf_fire_spit"].cooldown
    assert snap.me.abilities[0].cooldown_left == pytest.approx(cooldown, abs=0.1)
    assert snap.units[0].resources[0].value == 360


def test_dead_heroes_respawn_after_a_while(server: GameServer) -> None:
    alice = connect(server, ALICE)
    connect(server, BOB)
    unit = server.sim.units[alice.unit_id]
    unit.health = 1
    unit.dots.append(DamageOverTimeStatus(100, 99, 0))
    (snap,) = snapshots_for(server, ALICE)
    assert next(u for u in snap.units if u.id == alice.unit_id).dead
    assert snap.me.respawn_in == pytest.approx(RESPAWN_TIME, abs=0.1)
    for _ in range(int(RESPAWN_TIME * 30) + 2):
        server.step(0.0)
    assert not unit.dead
    assert unit.health == unit.max_health


def test_unknown_hero_falls_back_to_a_default(server: GameServer) -> None:
    (reply,) = send(server, ALICE, ConnectRequest(PROTOCOL_VERSION, "x", "no_such_hero"))
    assert isinstance(reply, ConnectAccept)
    assert server.sim.units[reply.unit_id].hero == server.data.hero_ids[0]


def test_huge_snapshots_drop_effects_instead_of_failing() -> None:
    units = tuple(UnitState(i, 0, 0, 0, Vec2(0, 0), 0, 1, 1) for i in range(30))
    projectiles = tuple(ProjectileState(i, 1, 1, Vec2(0, 0)) for i in range(60))
    snapshot = Snapshot(1, 0, units, projectiles)
    decoded = decode(_encode_snapshot(snapshot))
    assert isinstance(decoded, Snapshot)
    assert len(decoded.units) == 30
    assert decoded.projectiles == ()


def test_kills_deaths_and_assists_are_counted() -> None:
    from moba_server.game_server import ASSIST_WINDOW  # noqa: PLC0415

    server = GameServer(
        "test_arena", load_map(map_file(DATA, "test_arena")), load_game_data(DATA), max_players=3
    )
    carol: Address = ("10.0.0.3", 5000)
    a, b, c = (connect(server, addr).unit_id for addr in (ALICE, BOB, carol))
    sim = server.sim
    victim = sim.units[c]
    victim.damaged_by[b] = sim.time  # Bob helped...
    victim.damaged_by[a] = sim.time - ASSIST_WINDOW - 1  # ...Alice too, but too long ago
    victim.dots.append(DamageOverTimeStatus(1e9, sim.time + 1, a))  # dies during the step
    server.step(0.0)
    board = server._scoreboard()  # pyright: ignore[reportPrivateUsage]
    scores = {p.unit_id: (p.kills, p.deaths, p.assists) for p in board.players}
    assert scores == {a: (1, 0, 0), b: (0, 0, 1), c: (0, 1, 0)}
    assert [(k.killer, k.victim) for k in board.kills] == [(a, c)]
    assert decode(encode(board)) == board


def test_scoreboards_are_sent_a_few_times_per_second(server: GameServer) -> None:
    connect(server, ALICE, "Alice")
    boards = [
        m
        for t in range(30)
        for data, _ in server.step(t / 30)
        if isinstance(m := decode(data), Scoreboard)
    ]
    assert 2 <= len(boards) <= 4
    assert boards[-1].players[0].name == "Alice"


def test_snapshots_echo_the_ping_with_the_time_it_was_held(server: GameServer) -> None:
    connect(server, ALICE)
    (first,) = snapshots_for(server, ALICE, now=0.0)
    assert first.ping_echo == 0  # nothing to echo yet
    send(server, ALICE, ClientInput(0, 1, (), ping=4242), now=1.0)
    (snapshot,) = snapshots_for(server, ALICE, now=1.025)
    assert snapshot.ping_echo == 4242
    assert snapshot.ping_held_ms == 25


def test_attack_move_order_reaches_the_hero(server: GameServer) -> None:
    accept = connect(server, ALICE)
    hero = server.sim.units[accept.unit_id]
    goal = hero.pos + Vec2(3, 0)
    send(server, ALICE, ClientInput(0, 1, (AttackMoveOrder(goal),)))
    server.step(0.0)
    assert hero.attack_move == goal
    for _ in range(60):
        server.step(0.0)
    assert hero.pos.distance_to(goal) < 0.01
