"""Server entry point: `uv run moba-server`."""

import argparse
import logging
import select
import socket
import time
from pathlib import Path

from moba_server.game_server import Address, GameServer, Outgoing
from moba_server.tick_clock import TickClock
from moba_shared.constants import DEFAULT_PORT, PROTOCOL_VERSION, TICK_DT, TICK_RATE
from moba_shared.game_data import load_game_data
from moba_shared.map_data import load_map, map_file

log = logging.getLogger("moba_server")

RECV_BUFFER = 2048


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA dedicated server")
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--map", default="sky_bridge", help="map id (file name in data/maps)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--name", default="MOBA server", help="shown in the LAN server list")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    map_data = load_map(map_file(args.data_dir, args.map))
    server = GameServer(args.map, map_data, load_game_data(args.data_dir), name=args.name)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.host, args.port))
    sock.setblocking(False)
    log.info(
        "Listening on %s:%d | map %r | protocol v%d | %d Hz | Ctrl+C to stop",
        args.host, args.port, server.sim.map.name, PROTOCOL_VERSION, TICK_RATE,
    )  # fmt: skip
    try:
        run(sock, server, TickClock(TICK_DT))
    except KeyboardInterrupt:
        log.info("Server stopped.")
    finally:
        sock.close()


def run(sock: socket.socket, server: GameServer, clock: TickClock) -> None:
    """Main loop: wait for packets until the next tick is due, then run due ticks."""
    while True:
        readable, _, _ = select.select([sock], [], [], clock.time_until_next())
        if readable:
            for data, addr in _drain(sock):
                _send(sock, server.receive(data, addr, time.monotonic()))
        for _ in range(clock.due_ticks()):
            _send(sock, server.step(time.monotonic()))


def _drain(sock: socket.socket) -> list[tuple[bytes, Address]]:
    packets: list[tuple[bytes, Address]] = []
    while True:
        try:
            data, addr = sock.recvfrom(RECV_BUFFER)
        except BlockingIOError:
            return packets
        except ConnectionResetError:
            # Windows reports "port unreachable" for an earlier send as an error here
            # (e.g. a client closed). Not fatal for a UDP server.
            continue
        packets.append((data, (addr[0], addr[1])))


def _send(sock: socket.socket, packets: list[Outgoing]) -> None:
    for data, addr in packets:
        try:
            sock.sendto(data, addr)
        except OSError as e:
            log.debug("send to %s failed: %s", addr, e)


if __name__ == "__main__":
    main()
