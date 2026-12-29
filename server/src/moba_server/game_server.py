"""The server's connection and game logic, without any sockets.

Bytes go in through `receive`, bytes come out of `receive` and `step`: main.py does the
actual network I/O. That keeps all of this testable in memory.
"""

import logging
from dataclasses import dataclass

from moba_shared.commands import MoveCommand, StopCommand
from moba_shared.constants import PROTOCOL_VERSION, TICK_RATE
from moba_shared.map_data import MapData
from moba_shared.protocol import (
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    Message,
    MoveOrder,
    ProtocolError,
    Snapshot,
    StopOrder,
    UnitState,
    decode,
    encode,
)
from moba_shared.simulation import Simulation

log = logging.getLogger(__name__)

type Address = tuple[str, int]
type Outgoing = tuple[bytes, Address]

CLIENT_TIMEOUT = 5.0
"""Seconds without any packet before a client is dropped."""
MAX_PLAYERS = 16
MAX_NAME_LENGTH = 16


@dataclass(slots=True)
class Client:
    addr: Address
    player_id: int
    name: str
    unit_id: int
    last_heard: float
    last_order_seq: int = 0


class GameServer:
    def __init__(
        self,
        map_id: str,
        map_data: MapData,
        max_players: int = MAX_PLAYERS,
        timeout: float = CLIENT_TIMEOUT,
    ) -> None:
        if not map_data.spawns:
            raise ValueError(f"map {map_id!r} has no spawn points")
        self.map_id = map_id
        self.sim = Simulation(map_data)
        self.clients: dict[Address, Client] = {}
        self.max_players = max_players
        self.timeout = timeout
        self._next_player_id = 1
        self._next_spawn = 0

    def receive(self, data: bytes, addr: Address, now: float) -> list[Outgoing]:
        """Handle one incoming packet; returns immediate replies."""
        try:
            msg = decode(data)
        except ProtocolError:
            return []  # garbage, wrong game, or a broken client: ignore it
        client = self.clients.get(addr)
        if client is not None:
            client.last_heard = now
        return self._handle(msg, addr, client, now)

    def step(self, now: float) -> list[Outgoing]:
        """Run one simulation tick and return a snapshot for every client."""
        out: list[Outgoing] = []
        for client in list(self.clients.values()):
            if now - client.last_heard > self.timeout:
                self._remove(client, "timed out")
                out.append((encode(Disconnect("timed out")), client.addr))

        self.sim.step()
        units = tuple(
            UnitState(u.id, u.team, u.pos, u.facing) for u in self.sim.units.values()
        )  # every unit for now; filtered by fog of war later
        for client in self.clients.values():
            snapshot = Snapshot(self.sim.tick, client.last_order_seq, units)
            out.append((encode(snapshot), client.addr))
        return out

    def _handle(
        self, msg: Message, addr: Address, client: Client | None, now: float
    ) -> list[Outgoing]:
        match msg:
            case ConnectRequest():
                return [(encode(self._connect(msg, addr, client, now)), addr)]
            case ClientInput() if client is not None:
                self._apply_input(client, msg)
            case Disconnect() if client is not None:
                self._remove(client, "left")
            case _:
                pass  # input from strangers, or messages only a server sends
        return []

    def _connect(
        self, msg: ConnectRequest, addr: Address, client: Client | None, now: float
    ) -> ConnectAccept | ConnectReject:
        if client is None:
            if msg.protocol_version != PROTOCOL_VERSION:
                return ConnectReject(
                    f"version mismatch: server v{PROTOCOL_VERSION}, client v{msg.protocol_version}"
                )
            if len(self.clients) >= self.max_players:
                return ConnectReject("server is full")
            client = self._add(addr, msg.name, now)
        # A retried request (our accept got lost) gets the same answer again.
        return ConnectAccept(
            client.player_id, client.unit_id, self.map_id, self.sim.map.content_hash, TICK_RATE
        )

    def _add(self, addr: Address, requested_name: str, now: float) -> Client:
        player_id = self._next_player_id
        self._next_player_id += 1
        spawns = self.sim.map.spawns
        spawn = spawns[self._next_spawn % len(spawns)]
        self._next_spawn += 1
        unit = self.sim.spawn_unit(team=player_id, pos=spawn.pos)  # free-for-all for now
        name = _clean_name(requested_name) or f"Player {player_id}"
        client = Client(addr, player_id, name, unit.id, last_heard=now)
        self.clients[addr] = client
        log.info("%s joined from %s:%d (player %d)", name, *addr, player_id)
        return client

    def _remove(self, client: Client, why: str) -> None:
        self.sim.remove_unit(client.unit_id)
        del self.clients[client.addr]
        log.info("%s %s", client.name, why)

    def _apply_input(self, client: Client, msg: ClientInput) -> None:
        for i, order in enumerate(msg.orders):
            seq = msg.first_seq + i
            if seq <= client.last_order_seq:
                continue  # already applied: this is a resend
            client.last_order_seq = seq
            match order:
                case MoveOrder(target=target):
                    self.sim.submit(MoveCommand(client.unit_id, target))
                case StopOrder():
                    self.sim.submit(StopCommand(client.unit_id))


def _clean_name(name: str) -> str:
    return "".join(ch for ch in name if ch.isprintable()).strip()[:MAX_NAME_LENGTH]
