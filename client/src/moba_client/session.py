"""The client's side of the connection, without sockets: bytes in, bytes out."""

import math
from enum import Enum, auto

from moba_client.interpolation import SnapshotBuffer
from moba_shared.constants import PROTOCOL_VERSION
from moba_shared.protocol import (
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    Order,
    ProtocolError,
    Scoreboard,
    Snapshot,
    decode,
    encode,
)

CONNECT_RETRY = 0.5
CONNECT_TIMEOUT = 10.0
SERVER_TIMEOUT = 5.0
INPUT_INTERVAL = 1 / 30
MAX_PENDING_ORDERS = 64
PING_SMOOTHING = 0.1
"""Weight of each new round-trip sample in the ping shown (the rest is the old value)."""
MAX_PING_MS = 10_000
"""Samples above this are taken as broken (a clock jump) and ignored."""


class SessionState(Enum):
    CONNECTING = auto()
    CONNECTED = auto()
    CLOSED = auto()


class ClientSession:
    def __init__(self, name: str, now: float, hero: str = "") -> None:
        self.name = name
        self.hero = hero
        self.state = SessionState.CONNECTING
        self.accept: ConnectAccept | None = None
        self.close_reason: str | None = None
        self.snapshots = SnapshotBuffer()
        self.scoreboard: Scoreboard | None = None
        """The newest scoreboard: players, their scores, recent kills."""
        self._pending: list[tuple[int, Order]] = []
        """Orders the server has not confirmed yet, with their sequence numbers."""
        self._next_seq = 1
        self._started = now
        self._last_heard = now
        self._last_sent = -math.inf
        self._send_now = False
        self._now = now
        self.ping_ms: float | None = None
        """Smoothed round trip to the server and back, in ms (None until measured)."""

    @property
    def last_heard(self) -> float:
        """When the server was last heard from (same clock as `now`)."""
        return self._last_heard

    def order(self, order: Order) -> None:
        if self.state is not SessionState.CONNECTED:
            return
        self._pending.append((self._next_seq, order))
        self._next_seq += 1
        del self._pending[:-MAX_PENDING_ORDERS]  # server unreachable for a while: drop oldest
        self._send_now = True

    def receive(self, data: bytes, now: float) -> None:
        try:
            msg = decode(data)
        except ProtocolError:
            return
        match msg:
            case ConnectAccept() if self.state is SessionState.CONNECTING:
                self.accept = msg
                self.state = SessionState.CONNECTED
                self._last_heard = now
            case ConnectReject() if self.state is SessionState.CONNECTING:
                self._close(f"refused: {msg.reason}")
            case Snapshot() if self.state is SessionState.CONNECTED:
                self._last_heard = now
                self._measure_ping(msg, now)
                self._pending = [(s, o) for s, o in self._pending if s > msg.last_order_seq]
                self.snapshots.add(msg)
            case Scoreboard() if self.state is SessionState.CONNECTED:
                if self.scoreboard is None or msg.tick > self.scoreboard.tick:
                    self.scoreboard = msg
            case Disconnect() if self.state is not SessionState.CLOSED:
                self._close(f"disconnected: {msg.reason}")
            case _:
                pass

    def outgoing(self, now: float) -> list[bytes]:
        """Packets to send now. Call every frame."""
        match self.state:
            case SessionState.CONNECTING:
                if now - self._started > CONNECT_TIMEOUT:
                    self._close("could not reach the server")
                elif now - self._last_sent >= CONNECT_RETRY:
                    self._last_sent = now
                    return [encode(ConnectRequest(PROTOCOL_VERSION, self.name, self.hero))]
            case SessionState.CONNECTED:
                if now - self._last_heard > SERVER_TIMEOUT:
                    self._close("connection lost")
                elif self._send_now or now - self._last_sent >= INPUT_INTERVAL:
                    self._last_sent = now
                    self._send_now = False
                    self._now = now
                    return [encode(self._input())]
            case SessionState.CLOSED:
                pass
        return []

    def disconnect(self) -> list[bytes]:
        """Packets to send when quitting; closes the session."""
        was_open = self.state is not SessionState.CLOSED
        self._close("quit")
        return [encode(Disconnect("quit"))] if was_open else []

    def _input(self) -> ClientInput:
        latest = self.snapshots.latest
        first_seq = self._pending[0][0] if self._pending else self._next_seq
        orders = tuple(o for _, o in self._pending)
        return ClientInput(latest.tick if latest else 0, first_seq, orders, _stamp(self._now))

    def _measure_ping(self, snapshot: Snapshot, now: float) -> None:
        if not snapshot.ping_echo:
            return
        rtt = ((_stamp(now) - snapshot.ping_echo) & 0xFFFFFFFF) - snapshot.ping_held_ms
        if not 0 <= rtt <= MAX_PING_MS:
            return
        if self.ping_ms is None:
            self.ping_ms = float(rtt)
        else:
            self.ping_ms += (rtt - self.ping_ms) * PING_SMOOTHING

    def _close(self, reason: str) -> None:
        if self.state is not SessionState.CLOSED:
            self.state = SessionState.CLOSED
            self.close_reason = reason


def _stamp(now: float) -> int:
    """A clock reading as the protocol's ping stamp: ms, wrapping at 2^32, never 0."""
    return round(now * 1000) & 0xFFFFFFFF or 1
