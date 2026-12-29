from pathlib import Path

import pytest

from moba_server.game_server import Address, GameServer
from moba_shared.constants import PROTOCOL_VERSION
from moba_shared.geometry import Vec2
from moba_shared.map_data import load_map, map_file
from moba_shared.protocol import (
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    Message,
    MoveOrder,
    Snapshot,
    decode,
    encode,
)

DATA = Path(__file__).parent.parent / "data"
ALICE: Address = ("10.0.0.1", 5000)
BOB: Address = ("10.0.0.2", 5000)


@pytest.fixture
def server() -> GameServer:
    return GameServer("test_arena", load_map(map_file(DATA, "test_arena")), max_players=2)


def send(server: GameServer, addr: Address, msg: Message, now: float = 0.0) -> list[Message]:
    return [decode(data) for data, _ in server.receive(encode(msg), addr, now)]


def connect(server: GameServer, addr: Address, name: str = "") -> ConnectAccept:
    (reply,) = send(server, addr, ConnectRequest(PROTOCOL_VERSION, name))
    assert isinstance(reply, ConnectAccept)
    return reply


def snapshots_for(server: GameServer, addr: Address, now: float = 0.0) -> list[Snapshot]:
    out = [decode(data) for data, to in server.step(now) if to == addr]
    return [m for m in out if isinstance(m, Snapshot)]


def test_connect_spawns_a_hero(server: GameServer) -> None:
    accept = connect(server, ALICE, "Alice")
    assert accept.map_id == "test_arena"
    assert accept.map_hash == server.sim.map.content_hash
    assert accept.unit_id in server.sim.units
    assert server.clients[ALICE].name == "Alice"
    (snap,) = snapshots_for(server, ALICE)
    assert [u.id for u in snap.units] == [accept.unit_id]


def test_retried_connect_gets_the_same_answer(server: GameServer) -> None:
    assert connect(server, ALICE) == connect(server, ALICE)
    assert len(server.sim.units) == 1


def test_wrong_protocol_version_is_refused(server: GameServer) -> None:
    (reply,) = send(server, ALICE, ConnectRequest(PROTOCOL_VERSION + 1, "x"))
    assert isinstance(reply, ConnectReject)
    assert "version" in reply.reason
    assert not server.clients


def test_full_server_refuses(server: GameServer) -> None:
    connect(server, ALICE)
    connect(server, BOB)
    (reply,) = send(server, ("10.0.0.3", 1), ConnectRequest(PROTOCOL_VERSION, "x"))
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
