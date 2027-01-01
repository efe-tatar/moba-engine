"""The server's connection and game logic, without any sockets.

Bytes go in through `receive`, bytes come out of `receive` and `step`: main.py does the
actual network I/O. That keeps all of this testable in memory.
"""

import logging
import math
import random
from dataclasses import dataclass, replace

from moba_shared.commands import (
    AttackCommand,
    AttackMoveCommand,
    CastCommand,
    MoveCommand,
    StopCommand,
)
from moba_shared.constants import PROTOCOL_VERSION, TICK_RATE
from moba_shared.effects import Visual
from moba_shared.game_data import GameData
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData
from moba_shared.protocol import (
    ORB_ID_BASE,
    UNIT_DEAD,
    UNIT_EMPOWERED,
    UNIT_HASTED,
    UNIT_SLOWED,
    UNIT_STUNNED,
    AbilityState,
    AttackMoveOrder,
    AttackOrder,
    CastOrder,
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    EventState,
    KillInfo,
    Message,
    MoveOrder,
    PlayerInfo,
    PowerupState,
    ProjectileState,
    ProtocolError,
    ResourceState,
    Scoreboard,
    SelfState,
    ServerInfo,
    ServerQuery,
    Snapshot,
    StatusState,
    StopOrder,
    UnitState,
    decode,
    encode,
    pack_action,
)
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

log = logging.getLogger(__name__)

type Address = tuple[str, int]
type Outgoing = tuple[bytes, Address]

CLIENT_TIMEOUT = 5.0
"""Seconds without any packet before a client is dropped."""
MAX_PLAYERS = 16
MAX_NAME_LENGTH = 16
RESPAWN_TIME = 5.0
MAX_SHOWN_STATUSES = 8
"""At most this many of your statuses are sent to your HUD."""
"""Seconds; will come from the game mode later."""
EVENT_RESEND_TICKS = 10
"""Visual events are repeated in this many snapshots, in case some get lost."""
SCOREBOARD_INTERVAL = 10
"""Ticks between scoreboard messages."""
ASSIST_WINDOW = 10.0
"""Damaging a hero this many seconds before it dies counts as an assist."""
KILL_FEED_TIME = 12.0
"""Seconds a kill stays in the scoreboard messages (for the kill feed)."""


@dataclass(slots=True)
class Client:
    addr: Address
    player_id: int
    name: str
    unit_id: int
    last_heard: float
    last_order_seq: int = 0
    team: int = 0
    kills: int = 0
    deaths: int = 0
    assists: int = 0
    respawn_at: float | None = None
    """Simulation time of the hero's respawn, while it is dead."""
    ping: int = 0
    """The `ping` stamp of the newest input, echoed in snapshots for the client's ping."""
    ping_at: float = 0.0
    """When that input arrived."""


class GameServer:
    def __init__(
        self,
        map_id: str,
        map_data: MapData,
        data: GameData,
        max_players: int = MAX_PLAYERS,
        timeout: float = CLIENT_TIMEOUT,
        name: str = "MOBA server",
    ) -> None:
        if not map_data.spawns:
            raise ValueError(f"map {map_id!r} has no spawn points")
        if not data.heroes:
            raise ValueError("no heroes in the game data")
        self.map_id = map_id
        self.name = _clean_name(name) or "MOBA server"
        self.instance = random.getrandbits(32)
        self.data = data
        self.sim = Simulation(map_data, data)
        for placed in map_data.structures:
            structure = data.structures.get(placed.kind)
            if structure is None:
                raise ValueError(f"map {map_id!r} uses unknown structure {placed.kind!r}")
            self.sim.spawn_structure(structure, placed.team, placed.pos)
        for placed in map_data.dummies:
            dummy = data.dummies.get(placed.kind)
            if dummy is None:
                raise ValueError(f"map {map_id!r} uses unknown dummy {placed.kind!r}")
            self.sim.spawn_dummy(dummy, placed.team, placed.pos)
        self.clients: dict[Address, Client] = {}
        self.max_players = max_players
        self.timeout = timeout
        self._next_player_id = 1
        self._next_spawn = 0
        self._kills: list[KillInfo] = []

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
        self._handle_deaths_and_respawns()

        units = tuple(self._unit_state(u) for u in self.sim.units.values())
        minion_ids = frozenset(u.id for u in self.sim.units.values() if u.minion is not None)
        projectiles = tuple(
            ProjectileState(p.id, p.owner, p.visual, p.pos) for p in self.sim.projectiles.values()
        ) + tuple(
            ProjectileState(
                ORB_ID_BASE + u.id,
                u.id,
                Visual.ORB_HELD if u.orb.attached else Visual.ORB,
                u.orb.pos,
            )
            for u in self.sim.units.values()
            if u.orb is not None and not u.dead
        )
        events = tuple(
            EventState(
                e.id, e.tick, e.kind, e.visual, e.pos, e.radius, e.direction, e.angle, e.duration
            )
            for e in self.sim.events
            if e.tick > self.sim.tick - EVENT_RESEND_TICKS
        )
        kinds = self.data.powerup_ids
        powerups = tuple(
            PowerupState(p.id, kinds.index(p.kind), p.pos)
            for p in self.sim.powerups
            if self.sim.time >= p.ready_at
        )
        for client in self.clients.values():
            snapshot = Snapshot(
                self.sim.tick,
                client.last_order_seq,
                units,
                projectiles,
                events,
                self._me(client),
                powerups,
                client.ping,
                max(0, round((now - client.ping_at) * 1000)) if client.ping else 0,
            )  # fmt: skip  (every unit for now; filtered by fog of war later)
            out.append((_encode_snapshot(snapshot, minion_ids), client.addr))
        if self.sim.tick % SCOREBOARD_INTERVAL == 1 and self.clients:
            board = encode(self._scoreboard())
            out += [(board, c.addr) for c in self.clients.values()]
        return out

    # --- messages -------------------------------------------------------------------------

    def _handle(
        self, msg: Message, addr: Address, client: Client | None, now: float
    ) -> list[Outgoing]:
        match msg:
            case ServerQuery():
                info = ServerInfo(
                    msg.nonce, self.instance, PROTOCOL_VERSION, self.name, self.sim.map.name,
                    len(self.clients), self.max_players,
                )  # fmt: skip
                return [(encode(info), addr)]
            case ConnectRequest():
                return [(encode(self._connect(msg, addr, client, now)), addr)]
            case ClientInput() if client is not None:
                if msg.ping:
                    client.ping, client.ping_at = msg.ping, now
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
            client = self._add(addr, msg.name, msg.hero, now)
        # A retried request (our accept got lost) gets the same answer again.
        return ConnectAccept(
            client.player_id, client.unit_id, self.map_id, self.data.content_hash, TICK_RATE
        )

    def _add(self, addr: Address, requested_name: str, hero_id: str, now: float) -> Client:
        player_id = self._next_player_id
        self._next_player_id += 1
        hero = self.data.heroes.get(hero_id) or self.data.heroes[self.data.hero_ids[0]]
        team = self._pick_team(player_id)
        unit = self.sim.spawn_hero(hero, team=team, pos=self._spawn_point(team))
        name = _clean_name(requested_name) or f"Player {player_id}"
        client = Client(addr, player_id, name, unit.id, last_heard=now, team=team)
        self.clients[addr] = client
        log.info("%s joined as %s from %s:%d (player %d)", name, hero.name, *addr, player_id)
        return client

    def _remove(self, client: Client, why: str) -> None:
        self.sim.remove_unit(client.unit_id)
        del self.clients[client.addr]
        log.info("%s %s", client.name, why)

    def _apply_input(self, client: Client, msg: ClientInput) -> None:
        unit_id = client.unit_id
        for i, order in enumerate(msg.orders):
            seq = msg.first_seq + i
            if seq <= client.last_order_seq:
                continue  # already applied: this is a resend
            client.last_order_seq = seq
            match order:
                case MoveOrder(target=target):
                    self.sim.submit(MoveCommand(unit_id, target))
                case StopOrder():
                    self.sim.submit(StopCommand(unit_id))
                case AttackOrder(target_id=target_id):
                    self.sim.submit(AttackCommand(unit_id, target_id))
                case CastOrder(slot=slot, target=target):
                    self.sim.submit(CastCommand(unit_id, slot, target))
                case AttackMoveOrder(target=target):
                    self.sim.submit(AttackMoveCommand(unit_id, target))

    # --- rules ----------------------------------------------------------------------------

    def _pick_team(self, player_id: int) -> int:
        """The smallest team on team maps (lowest first on ties); everyone alone otherwise."""
        teams = self.sim.map.teams
        if teams == 0:
            return player_id  # free-for-all: structures never exist on these maps
        sizes = [0] * teams
        for c in self.clients.values():
            sizes[c.team] += 1
        return sizes.index(min(sizes))

    def _spawn_point(self, team: int) -> Vec2:
        """Team maps: the team's own spawns. Free-for-all: take turns through every spawn."""
        spawns = self.sim.map.spawns
        if self.sim.map.teams:
            spawns = tuple(s for s in spawns if s.team == team) or spawns
        spawn = spawns[self._next_spawn % len(spawns)]
        self._next_spawn += 1
        return spawn.pos

    def _handle_deaths_and_respawns(self) -> None:
        by_unit = {c.unit_id: c for c in self.clients.values()}
        for unit_id, killer_id in self.sim.deaths:
            client = by_unit.get(unit_id)
            if client is not None:
                client.respawn_at = self.sim.time + RESPAWN_TIME
                self._score_kill(client, killer_id, by_unit)
                log.info("%s was killed by %s", client.name, self._name_of(killer_id, by_unit))
        for client in self.clients.values():
            if client.respawn_at is not None and self.sim.time >= client.respawn_at:
                client.respawn_at = None
                self.sim.respawn(client.unit_id, self._spawn_point(client.team))

    def _score_kill(self, victim: Client, killer_id: int, by_unit: dict[int, Client]) -> None:
        victim.deaths += 1
        killer = by_unit.get(killer_id)
        if killer is not None and killer is not victim:
            killer.kills += 1
        unit = self.sim.units.get(victim.unit_id)
        if unit is not None:
            for helper_id, at in unit.damaged_by.items():
                helper = by_unit.get(helper_id)
                recent = self.sim.time - at <= ASSIST_WINDOW
                if helper is not None and helper not in (killer, victim) and recent:
                    helper.assists += 1
            unit.damaged_by.clear()
        self._kills.append(KillInfo(self.sim.tick, killer_id, victim.unit_id))

    def _scoreboard(self) -> Scoreboard:
        horizon = self.sim.tick - KILL_FEED_TIME * TICK_RATE
        self._kills = [k for k in self._kills if k.tick > horizon]
        players = tuple(self._player_info(c) for c in self.clients.values())
        return Scoreboard(self.sim.tick, players, tuple(self._kills[-8:]))

    def _player_info(self, c: Client) -> PlayerInfo:
        respawn_in = max(0.0, c.respawn_at - self.sim.time) if c.respawn_at else 0.0
        kind = self._kind_index(self.sim.units.get(c.unit_id))
        return PlayerInfo(
            c.player_id, c.unit_id, c.team, kind, c.kills, c.deaths, c.assists, respawn_in, c.name
        )

    def _kind_index(self, u: Unit | None) -> int:
        kind_id = (u.hero or u.structure or u.dummy or u.minion) if u else None
        kinds = self.data.unit_kinds
        return kinds.index(kind_id) + 1 if kind_id in kinds else 0

    def _name_of(self, unit_id: int, by_unit: dict[int, Client]) -> str:
        client = by_unit.get(unit_id)
        if client is not None:
            return client.name
        unit = self.sim.units.get(unit_id)
        if unit is None:
            return "?"
        thing = (
            self.data.structures.get(unit.structure or "")
            or self.data.dummies.get(unit.dummy or "")
            or self.data.minions.get(unit.minion or "")
        )
        return thing.name if thing else "?"

    # --- snapshots ------------------------------------------------------------------------

    def _unit_state(self, u: Unit) -> UnitState:
        kind = self._kind_index(u)
        resources = tuple(
            ResourceState(self.data.resource_ids.index(p.resource), int(p.value), int(p.max))
            for p in u.pools
            if p.resource in self.data.resources
        )
        return UnitState(
            u.id, u.team, kind, self._flags(u), u.pos, u.facing,
            math.ceil(u.health), math.ceil(u.max_health), resources, math.ceil(u.shield()),
            pack_action(u.action, u.actions),
        )  # fmt: skip

    def _flags(self, u: Unit) -> int:
        if u.dead:
            return UNIT_DEAD
        flags = 0
        if u.stunned(self.sim.time):
            flags |= UNIT_STUNNED
        speeds = [
            m.multiplier * (1 + m.percent / 100) + m.flat
            for s in u.statuses for m in s.definition.modifiers if m.stat == "move_speed"
        ]  # fmt: skip
        if any(v < 1 for v in speeds):
            flags |= UNIT_SLOWED
        if any(v > 1 for v in speeds):
            flags |= UNIT_HASTED
        if u.has_trigger("attack_hit"):
            flags |= UNIT_EMPOWERED
        return flags

    def _me(self, client: Client) -> SelfState:
        unit = self.sim.units.get(client.unit_id)
        if unit is None:
            return SelfState()
        abilities = tuple(
            AbilityState(
                self.data.ability_ids.index(slot.ability),
                max(0.0, slot.ready_at - self.sim.time),
                self.data.abilities[slot.ability].cooldown,
            )
            for slot in unit.slots
            if slot.ability in self.data.abilities
        )
        respawn_in = max(0.0, client.respawn_at - self.sim.time) if client.respawn_at else 0.0
        names = self.data.status_names
        statuses = tuple(
            StatusState(
                names.index(s.definition.name),
                max(0.0, s.until - self.sim.time),
                s.definition.duration,
            )
            for s in unit.statuses
            if s.definition.name in names
        )[:MAX_SHOWN_STATUSES]
        return SelfState(abilities, respawn_in, statuses)


def _encode_snapshot(snapshot: Snapshot, minion_ids: frozenset[int] = frozenset()) -> bytes:
    """Encode, dropping the least important parts if it would not fit in one packet: events,
    then projectiles, then dead minions, then the newest minions."""
    for attempt in (
        snapshot,
        replace(snapshot, events=()),
        replace(snapshot, events=(), projectiles=()),
    ):
        try:
            return encode(attempt)
        except ProtocolError:
            continue
    units = [u for u in snapshot.units if not (u.dead and u.id in minion_ids)]
    while True:
        try:
            return encode(replace(snapshot, units=tuple(units), events=(), projectiles=()))
        except ProtocolError:
            newest = max((u.id for u in units if u.id in minion_ids), default=None)
            if newest is None:
                raise
            units = [u for u in units if u.id != newest]


def _clean_name(name: str) -> str:
    return "".join(ch for ch in name if ch.isprintable()).strip()[:MAX_NAME_LENGTH]
