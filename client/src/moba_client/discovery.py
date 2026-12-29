"""Finds game servers on the local network.

Every few seconds a ServerQuery is broadcast to the default port (and sent to this
machine directly, since broadcasts do not always loop back). Servers answer with a
ServerInfo; a server that stops answering drops off the list.
"""

import contextlib
import random
import socket
from dataclasses import dataclass

from moba_shared.constants import DEFAULT_PORT, PROTOCOL_VERSION
from moba_shared.protocol import ProtocolError, ServerInfo, ServerQuery, decode, encode

QUERY_INTERVAL = 2.0
FORGET_AFTER = 6.5
"""Seconds without an answer before a server leaves the list."""
RECV_BUFFER = 2048

type Address = tuple[str, int]


@dataclass(frozen=True, slots=True)
class FoundServer:
    address: Address
    name: str
    map_name: str
    players: int
    max_players: int
    ping_ms: int
    compatible: bool
    """Same protocol version as this client."""
    seen_at: float


class ServerBrowser:
    def __init__(self, targets: tuple[Address, ...] | None = None) -> None:
        self.targets = targets or (("255.255.255.255", DEFAULT_PORT), ("127.0.0.1", DEFAULT_PORT))
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self._sock.setblocking(False)
        self._sent: dict[int, float] = {}
        """nonce -> when that query left, to time the answers."""
        self._servers: dict[int, FoundServer] = {}
        """By server instance: a server answers at each address it is heard on."""
        self._last_query = -QUERY_INTERVAL

    def servers(self) -> list[FoundServer]:
        """Known servers, compatible first, then by name."""
        return sorted(
            self._servers.values(), key=lambda s: (not s.compatible, s.name.lower(), s.address)
        )

    def update(self, now: float) -> None:
        if now - self._last_query >= QUERY_INTERVAL:
            self._last_query = now
            self._query(now)
        while True:
            try:
                data, addr = self._sock.recvfrom(RECV_BUFFER)
            except BlockingIOError:
                break
            except ConnectionResetError:
                continue  # Windows: nobody listens on a port we asked; not an error
            except OSError:
                break
            self.receive(data, (addr[0], addr[1]), now)
        for instance in [i for i, s in self._servers.items() if now - s.seen_at > FORGET_AFTER]:
            del self._servers[instance]

    def receive(self, data: bytes, addr: Address, now: float) -> None:
        try:
            msg = decode(data)
        except ProtocolError:
            return
        if not isinstance(msg, ServerInfo) or msg.nonce not in self._sent:
            return  # not an answer to one of our queries
        ping = round((now - self._sent[msg.nonce]) * 1000)
        old = self._servers.get(msg.instance)
        if old is not None and old.seen_at >= now:
            return
        address = old.address if old is not None else addr  # keep the first one heard
        self._servers[msg.instance] = FoundServer(
            address, msg.name, msg.map_name, msg.players, msg.max_players, ping,
            msg.protocol_version == PROTOCOL_VERSION, now,
        )  # fmt: skip

    def close(self) -> None:
        self._sock.close()

    def _query(self, now: float) -> None:
        nonce = random.getrandbits(32)
        self._sent = {n: t for n, t in self._sent.items() if now - t < FORGET_AFTER}
        self._sent[nonce] = now
        packet = encode(ServerQuery(nonce))
        for target in self.targets:
            with contextlib.suppress(OSError):  # no network, or broadcast not allowed
                self._sock.sendto(packet, target)
