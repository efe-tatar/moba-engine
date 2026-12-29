"""Server and clients together: first in memory, then over real UDP sockets."""

import socket
import time
from pathlib import Path

from moba_client.session import ClientSession, SessionState
from moba_server.game_server import Address, GameServer
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import load_map, map_file
from moba_shared.protocol import MoveOrder

DATA = Path(__file__).parent.parent / "data"
DT = 1 / 30


def new_server() -> GameServer:
    return GameServer("test_arena", load_map(map_file(DATA, "test_arena")), load_game_data(DATA))


def test_two_clients_see_each_other_move_in_memory() -> None:
    server = new_server()
    clients: dict[Address, ClientSession] = {
        ("10.0.0.1", 1): ClientSession("Alice", 0.0),
        ("10.0.0.2", 1): ClientSession("Bob", 0.0),
    }
    target = Vec2(12.5, 1.5)
    now = 0.0
    for frame in range(150):
        now = frame * DT
        for addr, session in clients.items():
            for packet in session.outgoing(now):
                for reply, to in server.receive(packet, addr, now):
                    clients[to].receive(reply, now)
        for packet, to in server.step(now):
            clients[to].receive(packet, now)
        alice = clients[("10.0.0.1", 1)]
        if frame == 10:
            assert alice.state is SessionState.CONNECTED
            alice.order(MoveOrder(target))
        for session in clients.values():
            session.snapshots.advance(DT)

    alice, bob = clients.values()
    assert alice.accept is not None
    seen_by_bob = {u.id: u for u in bob.snapshots.units()}
    assert set(seen_by_bob) == {alice.accept.unit_id, bob.accept.unit_id if bob.accept else 0}
    assert seen_by_bob[alice.accept.unit_id].pos == target


def test_over_real_udp_sockets() -> None:
    server = new_server()
    server_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server_sock.bind(("127.0.0.1", 0))
    server_sock.settimeout(0.01)
    client_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client_sock.connect(server_sock.getsockname())
    client_sock.settimeout(0.01)
    session = ClientSession("Efe", time.monotonic())

    def pump() -> None:
        now = time.monotonic()
        for packet in session.outgoing(now):
            client_sock.send(packet)
        try:
            while True:
                data, addr = server_sock.recvfrom(2048)
                for reply, to in server.receive(data, (addr[0], addr[1]), now):
                    server_sock.sendto(reply, to)
        except TimeoutError:
            pass
        for packet, to in server.step(now):
            server_sock.sendto(packet, to)
        try:
            while True:
                session.receive(client_sock.recv(2048), now)
        except TimeoutError:
            pass

    try:
        for _ in range(50):
            pump()
            if session.snapshots.latest is not None:
                break
        assert session.state is SessionState.CONNECTED
        assert session.snapshots.latest is not None
        assert len(session.snapshots.latest.units) == 1
        client_sock.send(session.disconnect()[0])
        for _ in range(5):
            pump()
        assert not server.clients
    finally:
        server_sock.close()
        client_sock.close()
