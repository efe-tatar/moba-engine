"""Socket + session + map loading: everything a client needs to talk to a server."""

import contextlib
import socket
import time
from pathlib import Path

from moba_client.session import ClientSession, SessionState
from moba_shared.data_reader import DataError
from moba_shared.game_data import GameData, load_game_data
from moba_shared.map_data import MapData, MapError, load_map, map_file
from moba_shared.protocol import Order

RECV_BUFFER = 2048


class Connection:
    def __init__(
        self,
        host: str,
        port: int,
        name: str,
        data_dir: Path,
        hero: str = "",
        data: GameData | None = None,
    ) -> None:
        """Raises OSError if the host name cannot be resolved."""
        self.server = (host, port)
        self.data_dir = data_dir
        self.data: GameData = data or load_game_data(data_dir)
        self.session = ClientSession(name, time.monotonic(), hero)
        self.map: MapData | None = None
        self.error: str | None = None
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.connect(self.server)
        except OSError:
            self._sock.close()
            raise
        self._sock.setblocking(False)

    @property
    def my_unit_id(self) -> int | None:
        accept = self.session.accept
        return accept.unit_id if accept else None

    def update(self, now: float) -> None:
        """Receive and send packets. Call once per frame."""
        while True:
            try:
                data = self._sock.recv(RECV_BUFFER)
            except BlockingIOError:
                break
            except ConnectionResetError:
                continue  # Windows: server port not open (yet); connect retries cover it
            self.session.receive(data, now)
        if self.session.accept and self.map is None and self.error is None:
            self._load_map()
        for packet in self.session.outgoing(now):
            self._send(packet)

    def order(self, order: Order) -> None:
        if self.map is not None:
            self.session.order(order)

    def close(self) -> None:
        for packet in self.session.disconnect():
            self._send(packet)
        self._sock.close()

    def status_text(self) -> str:
        if self.error:
            return f"ERROR: {self.error}"
        match self.session.state:
            case SessionState.CONNECTING:
                return f"Connecting to {self.server[0]}:{self.server[1]}..."
            case SessionState.CLOSED:
                return f"Closed: {self.session.close_reason}"
            case SessionState.CONNECTED:
                latest = self.session.snapshots.latest
                units = len(latest.units) if latest else 0
                return f"Connected | {units} units"

    def _send(self, packet: bytes) -> None:
        # Lost packets are expected with UDP; the session resends what matters.
        with contextlib.suppress(OSError):
            self._sock.send(packet)

    def _load_map(self) -> None:
        assert self.session.accept is not None
        accept = self.session.accept
        if accept.data_hash != self.data.content_hash:
            self._fail("your game data differs from the server's (update your copy)")
            return
        try:
            self.map = load_map(map_file(self.data_dir, accept.map_id))
        except (MapError, DataError, OSError) as e:
            self._fail(f"cannot load map {accept.map_id!r}: {e}")

    def _fail(self, error: str) -> None:
        self.error = error
        for packet in self.session.disconnect():
            self._send(packet)
