"""Network messages and their binary encoding.

Every packet: MAGIC (4 bytes) + message type (u8) + body. All numbers are little-endian.
`decode` raises ProtocolError on anything malformed; callers drop such packets.
"""

import math
import struct
from dataclasses import dataclass
from enum import IntEnum

from moba_shared.geometry import Vec2

MAGIC = b"MOBA"
MAX_PACKET_SIZE = 1200
"""Stay under typical internet MTUs so packets are never fragmented."""

_HEADER = struct.Struct("<4sB")
_UNIT_STATE = struct.Struct("<IHBBHHBHHHBB")
"""Compact, so a whole battle with minion waves fits in one packet (21 bytes a unit)."""
POS_STEPS = 64
"""Unit positions are sent in 1/64ths of a cell (up to 1024 cells)."""
FACING_STEPS = 256
"""Facings are sent in 256ths of a turn."""
_RESOURCE_STATE = struct.Struct("<BHH")
_PROJECTILE_STATE = struct.Struct("<IIBff")
_EVENT_STATE = struct.Struct("<IIBBffffff")
_ABILITY_STATE = struct.Struct("<Hff")
_STATUS_STATE = struct.Struct("<Hff")
_POWERUP_STATE = struct.Struct("<IBff")
_PLAYER_INFO = struct.Struct("<IIHBHHHf")
_KILL_INFO = struct.Struct("<III")


class ProtocolError(ValueError):
    pass


class MsgType(IntEnum):
    CONNECT_REQUEST = 1
    CONNECT_ACCEPT = 2
    CONNECT_REJECT = 3
    CLIENT_INPUT = 4
    SNAPSHOT = 5
    DISCONNECT = 6
    SCOREBOARD = 7
    SERVER_QUERY = 8
    SERVER_INFO = 9


class OrderKind(IntEnum):
    MOVE = 1
    STOP = 2
    ATTACK = 3
    CAST = 4
    ATTACK_MOVE = 5


# --- Orders: what a player asks their hero to do ---------------------------------------


@dataclass(frozen=True, slots=True)
class MoveOrder:
    target: Vec2


@dataclass(frozen=True, slots=True)
class StopOrder:
    pass


@dataclass(frozen=True, slots=True)
class AttackOrder:
    target_id: int


@dataclass(frozen=True, slots=True)
class CastOrder:
    slot: int
    target: Vec2
    """Cursor position on the ground."""


@dataclass(frozen=True, slots=True)
class AttackMoveOrder:
    """Walk to a point, fighting the enemies met on the way."""

    target: Vec2


type Order = MoveOrder | StopOrder | AttackOrder | CastOrder | AttackMoveOrder


# --- Messages -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConnectRequest:
    """Client -> server. Resent until answered."""

    protocol_version: int
    name: str
    hero: str
    """Hero id the player wants (until the lobby exists)."""


@dataclass(frozen=True, slots=True)
class ConnectAccept:
    """Server -> client."""

    player_id: int
    unit_id: int
    map_id: str
    data_hash: str
    """Hash of the whole data/ folder; the client must have identical data."""
    tick_rate: int


@dataclass(frozen=True, slots=True)
class ConnectReject:
    reason: str


@dataclass(frozen=True, slots=True)
class ClientInput:
    """Client -> server, about 30 times per second; also acts as the heartbeat.

    Carries every order the server has not confirmed yet: order i has sequence number
    first_seq + i. The server applies each sequence number once, in order.
    """

    ack_tick: int
    """Latest snapshot tick the client received."""
    first_seq: int
    orders: tuple[Order, ...]
    ping: int = 0
    """The client's clock when sent, in ms (wrapping at 2^32); 0 = none. The server echoes
    the latest one in its snapshots, so the client can measure the round trip."""


@dataclass(frozen=True, slots=True)
class ResourceState:
    resource: int
    """Index in GameData.resource_ids."""
    value: int
    max: int


# UnitState.flags bits
UNIT_DEAD = 1
UNIT_STUNNED = 2
UNIT_SLOWED = 4
UNIT_HASTED = 8
UNIT_EMPOWERED = 16
"""Next basic attack is empowered."""


@dataclass(frozen=True, slots=True)
class UnitState:
    id: int
    team: int
    kind: int
    """Index in GameData.unit_kinds + 1 (a hero or a structure); 0 = unknown."""
    flags: int
    pos: Vec2
    facing: float
    health: int
    """Rounded up, so a living unit never shows 0."""
    max_health: int
    resources: tuple[ResourceState, ...] = ()
    shield: int = 0
    """Damage its shields can still absorb."""
    action: int = 0
    """The unit's last action and how many it started: Action << ACTION_BITS | count. The
    client starts an animation whenever this changes."""

    @property
    def dead(self) -> bool:
        return bool(self.flags & UNIT_DEAD)


ACTION_BITS = 6
"""UnitState.action keeps this many bits of the action count."""


def pack_action(action: int, count: int) -> int:
    return (action << ACTION_BITS | count % (1 << ACTION_BITS)) & 0xFF


def unpack_action(value: int) -> tuple[int, int]:
    """(Action, count modulo 2**ACTION_BITS)."""
    return value >> ACTION_BITS, value & ((1 << ACTION_BITS) - 1)


ORB_ID_BASE = 0xF000_0000
"""A hero's orb is sent as a projectile with id ORB_ID_BASE + the owner's unit id."""


@dataclass(frozen=True, slots=True)
class ProjectileState:
    id: int
    owner: int
    """Unit that launched it (for drawing things like a hook's chain)."""
    visual: int
    pos: Vec2


@dataclass(frozen=True, slots=True)
class EventState:
    id: int
    tick: int
    kind: int
    visual: int
    pos: Vec2
    radius: float
    direction: float
    angle: float
    duration: float


@dataclass(frozen=True, slots=True)
class AbilityState:
    ability: int
    """Index in GameData.ability_ids."""
    cooldown_left: float
    cooldown_total: float


@dataclass(frozen=True, slots=True)
class StatusState:
    """A named status on your own hero (a buff or a debuff), for the HUD."""

    name: int
    """Index in GameData.status_names."""
    left: float
    """Seconds left (inf: until removed)."""
    total: float


@dataclass(frozen=True, slots=True)
class PowerupState:
    """A power-up that is up, waiting on the map."""

    id: int
    kind: int
    """Index in GameData.powerup_ids."""
    pos: Vec2


@dataclass(frozen=True, slots=True)
class SelfState:
    """Things only the player controlling the hero needs."""

    abilities: tuple[AbilityState, ...] = ()
    respawn_in: float = 0.0
    """Seconds until respawn while dead, else 0."""
    statuses: tuple[StatusState, ...] = ()


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Server -> client, every tick. Not reliable: newer snapshots replace lost ones."""

    tick: int
    last_order_seq: int
    """Highest order sequence number of this client the server has applied."""
    units: tuple[UnitState, ...]
    projectiles: tuple[ProjectileState, ...] = ()
    events: tuple[EventState, ...] = ()
    """Recent one-off visual events; repeated for a while, deduplicated by id."""
    me: SelfState = SelfState()
    powerups: tuple[PowerupState, ...] = ()
    ping_echo: int = 0
    """The `ping` of this client's latest input (0 = none yet)."""
    ping_held_ms: int = 0
    """How long the server had held that input when it sent this snapshot."""


@dataclass(frozen=True, slots=True)
class ServerQuery:
    """Anyone -> server: "who are you?" Broadcast on the LAN to find servers.

    Its layout never changes between versions, so servers can always answer it.
    """

    nonce: int
    """Echoed back, so the asker can match replies and time them (ping)."""


@dataclass(frozen=True, slots=True)
class ServerInfo:
    """Server -> whoever asked."""

    nonce: int
    instance: int
    """Random per server run: one server heard at two addresses is listed once."""
    protocol_version: int
    name: str
    map_name: str
    players: int
    max_players: int


@dataclass(frozen=True, slots=True)
class PlayerInfo:
    player_id: int
    unit_id: int
    team: int
    kind: int
    """The player's hero, like UnitState.kind."""
    kills: int
    deaths: int
    assists: int
    respawn_in: float
    """Seconds until the hero respawns; 0 while alive."""
    name: str


@dataclass(frozen=True, slots=True)
class KillInfo:
    tick: int
    killer: int
    """Unit id (a hero or a structure)."""
    victim: int


@dataclass(frozen=True, slots=True)
class Scoreboard:
    """Server -> client, a few times per second: who is playing and their scores.

    Not reliable: each one replaces the last. Recent kills are repeated for a while.
    """

    tick: int
    players: tuple[PlayerInfo, ...]
    kills: tuple[KillInfo, ...] = ()


@dataclass(frozen=True, slots=True)
class Disconnect:
    """Either direction: the sender is leaving or kicking the receiver."""

    reason: str


type Message = (
    ConnectRequest
    | ConnectAccept
    | ConnectReject
    | ClientInput
    | Snapshot
    | Scoreboard
    | ServerQuery
    | ServerInfo
    | Disconnect
)


# --- Encoding -----------------------------------------------------------------------------


class _Writer:
    def __init__(self, kind: MsgType) -> None:
        self._buf = bytearray(_HEADER.pack(MAGIC, kind))

    def u8(self, v: int) -> None:
        self._buf += struct.pack("<B", v)

    def u16(self, v: int) -> None:
        self._buf += struct.pack("<H", v)

    def u32(self, v: int) -> None:
        self._buf += struct.pack("<I", v)

    def f32(self, v: float) -> None:
        self._buf += struct.pack("<f", v)

    def string(self, v: str) -> None:
        raw = v.encode()
        if len(raw) > 255:
            raise ProtocolError("string too long")
        self.u8(len(raw))
        self._buf += raw

    def raw(self, b: bytes) -> None:
        self._buf += b

    def finish(self) -> bytes:
        if len(self._buf) > MAX_PACKET_SIZE:
            raise ProtocolError(f"packet of {len(self._buf)} bytes exceeds {MAX_PACKET_SIZE}")
        return bytes(self._buf)


def encode(msg: Message) -> bytes:
    try:
        return _encode(msg)
    except struct.error as e:
        raise ProtocolError(f"value out of range: {e}") from e


def _encode(msg: Message) -> bytes:
    match msg:
        case ConnectRequest():
            w = _Writer(MsgType.CONNECT_REQUEST)
            w.u16(msg.protocol_version)
            w.string(msg.name)
            w.string(msg.hero)
        case ConnectAccept():
            w = _Writer(MsgType.CONNECT_ACCEPT)
            w.u32(msg.player_id)
            w.u32(msg.unit_id)
            w.string(msg.map_id)
            w.string(msg.data_hash)
            w.u16(msg.tick_rate)
        case ConnectReject():
            w = _Writer(MsgType.CONNECT_REJECT)
            w.string(msg.reason)
        case ClientInput():
            w = _Writer(MsgType.CLIENT_INPUT)
            _write_input(w, msg)
        case Snapshot():
            w = _Writer(MsgType.SNAPSHOT)
            _write_snapshot(w, msg)
        case Scoreboard():
            w = _Writer(MsgType.SCOREBOARD)
            _write_scoreboard(w, msg)
        case ServerQuery():
            w = _Writer(MsgType.SERVER_QUERY)
            w.u32(msg.nonce)
        case ServerInfo():
            w = _write_server_info(msg)
        case Disconnect():
            w = _Writer(MsgType.DISCONNECT)
            w.string(msg.reason)
    return w.finish()


def _write_input(w: _Writer, msg: ClientInput) -> None:
    w.u32(msg.ack_tick)
    w.u32(msg.first_seq)
    w.u32(msg.ping)
    w.u8(len(msg.orders))
    for order in msg.orders:
        match order:
            case MoveOrder(target=t):
                w.u8(OrderKind.MOVE)
                w.f32(t.x)
                w.f32(t.y)
            case StopOrder():
                w.u8(OrderKind.STOP)
            case AttackOrder(target_id=target_id):
                w.u8(OrderKind.ATTACK)
                w.u32(target_id)
            case CastOrder(slot=slot, target=t):
                w.u8(OrderKind.CAST)
                w.u8(slot)
                w.f32(t.x)
                w.f32(t.y)
            case AttackMoveOrder(target=t):
                w.u8(OrderKind.ATTACK_MOVE)
                w.f32(t.x)
                w.f32(t.y)


def _write_server_info(msg: ServerInfo) -> _Writer:
    w = _Writer(MsgType.SERVER_INFO)
    w.u32(msg.nonce)
    w.u32(msg.instance)
    w.u16(msg.protocol_version)
    w.string(msg.name)
    w.string(msg.map_name)
    w.u16(msg.players)
    w.u16(msg.max_players)
    return w


def _write_scoreboard(w: _Writer, msg: Scoreboard) -> None:
    w.u32(msg.tick)
    w.u8(len(msg.players))
    for p in msg.players:
        w.raw(
            _PLAYER_INFO.pack(
                p.player_id, p.unit_id, p.team, p.kind,
                p.kills, p.deaths, p.assists, p.respawn_in,
            )
        )  # fmt: skip
        w.string(p.name)
    w.u8(len(msg.kills))
    for k in msg.kills:
        w.raw(_KILL_INFO.pack(k.tick, k.killer, k.victim))


def _pos_steps(v: float) -> int:
    return max(0, min(0xFFFF, round(v * POS_STEPS)))


def _write_snapshot(w: _Writer, msg: Snapshot) -> None:
    w.u32(msg.tick)
    w.u32(msg.last_order_seq)
    w.u32(msg.ping_echo)
    w.u16(min(msg.ping_held_ms, 0xFFFF))
    w.u16(len(msg.units))
    for u in msg.units:
        w.raw(
            _UNIT_STATE.pack(
                u.id, u.team, u.kind, u.flags, _pos_steps(u.pos.x), _pos_steps(u.pos.y),
                round(u.facing / math.tau * FACING_STEPS) % FACING_STEPS,
                min(u.health, 0xFFFF), min(u.max_health, 0xFFFF), min(u.shield, 0xFFFF),
                u.action & 0xFF, len(u.resources),
            )
        )  # fmt: skip
        for r in u.resources:
            w.raw(_RESOURCE_STATE.pack(r.resource, r.value, r.max))
    w.u16(len(msg.projectiles))
    for p in msg.projectiles:
        w.raw(_PROJECTILE_STATE.pack(p.id, p.owner, p.visual, p.pos.x, p.pos.y))
    w.u8(len(msg.events))
    for e in msg.events:
        w.raw(
            _EVENT_STATE.pack(
                e.id, e.tick, e.kind, e.visual, e.pos.x, e.pos.y,
                e.radius, e.direction, e.angle, e.duration,
            )
        )  # fmt: skip
    w.u8(len(msg.me.abilities))
    for a in msg.me.abilities:
        w.raw(_ABILITY_STATE.pack(a.ability, a.cooldown_left, a.cooldown_total))
    w.f32(msg.me.respawn_in)
    w.u8(len(msg.me.statuses))
    for st in msg.me.statuses:
        w.raw(_STATUS_STATE.pack(st.name, min(st.left, 1e9), min(st.total, 1e9)))
    w.u8(len(msg.powerups))
    for pu in msg.powerups:
        w.raw(_POWERUP_STATE.pack(pu.id, pu.kind, pu.pos.x, pu.pos.y))


# --- Decoding -----------------------------------------------------------------------------


class _Reader:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = _HEADER.size

    def _unpack(self, fmt: struct.Struct) -> tuple[int | float, ...]:
        try:
            values = fmt.unpack_from(self._data, self._pos)
        except struct.error:
            raise ProtocolError("packet too short") from None
        self._pos += fmt.size
        return values

    def u8(self) -> int:
        return int(self._unpack(_U8)[0])

    def u16(self) -> int:
        return int(self._unpack(_U16)[0])

    def u32(self) -> int:
        return int(self._unpack(_U32)[0])

    def f32(self) -> float:
        return _finite(float(self._unpack(_F32)[0]))

    def string(self) -> str:
        n = self.u8()
        raw = self._data[self._pos : self._pos + n]
        if len(raw) != n:
            raise ProtocolError("packet too short")
        self._pos += n
        try:
            return raw.decode()
        except UnicodeDecodeError:
            raise ProtocolError("invalid UTF-8") from None

    def unit_state(self) -> UnitState:
        uid, team, kind, flags, x, y, facing, hp, max_hp, shield, action, n = self._unpack(
            _UNIT_STATE
        )
        resources = tuple(self.resource_state() for _ in range(int(n)))
        turn = int(facing) / FACING_STEPS
        angle = math.tau * (turn - 1 if turn > 0.5 else turn)  # back to -pi..pi
        pos = Vec2(int(x) / POS_STEPS, int(y) / POS_STEPS)
        return UnitState(
            int(uid), int(team), int(kind), int(flags), pos, angle,
            int(hp), int(max_hp), resources, int(shield), int(action),
        )  # fmt: skip

    def resource_state(self) -> ResourceState:
        res, value, maximum = self._unpack(_RESOURCE_STATE)
        return ResourceState(int(res), int(value), int(maximum))

    def projectile_state(self) -> ProjectileState:
        pid, owner, visual, x, y = self._unpack(_PROJECTILE_STATE)
        return ProjectileState(int(pid), int(owner), int(visual), self._vec(x, y))

    def event_state(self) -> EventState:
        eid, tick, kind, visual, x, y, *rest = self._unpack(_EVENT_STATE)
        radius, direction, angle, duration = (_finite(float(v)) for v in rest)
        return EventState(
            int(eid), int(tick), int(kind), int(visual), self._vec(x, y),
            radius, direction, angle, duration,
        )  # fmt: skip

    def player_info(self) -> PlayerInfo:
        pid, uid, team, kind, kills, deaths, assists, respawn = self._unpack(_PLAYER_INFO)
        return PlayerInfo(
            int(pid), int(uid), int(team), int(kind), int(kills), int(deaths), int(assists),
            _finite(float(respawn)), self.string(),
        )  # fmt: skip

    def kill_info(self) -> KillInfo:
        tick, killer, victim = self._unpack(_KILL_INFO)
        return KillInfo(int(tick), int(killer), int(victim))

    def ability_state(self) -> AbilityState:
        ability, left, total = self._unpack(_ABILITY_STATE)
        return AbilityState(int(ability), _finite(float(left)), _finite(float(total)))

    def status_state(self) -> StatusState:
        name, left, total = self._unpack(_STATUS_STATE)
        return StatusState(int(name), _finite(float(left)), _finite(float(total)))

    def powerup_state(self) -> PowerupState:
        pid, kind, x, y = self._unpack(_POWERUP_STATE)
        return PowerupState(int(pid), int(kind), self._vec(x, y))

    @staticmethod
    def _vec(x: float, y: float) -> Vec2:
        return Vec2(_finite(float(x)), _finite(float(y)))

    def end(self) -> None:
        if self._pos != len(self._data):
            raise ProtocolError("unexpected trailing bytes")


_U8, _U16, _U32, _F32 = (struct.Struct(f) for f in ("<B", "<H", "<I", "<f"))


def _finite(v: float) -> float:
    if not math.isfinite(v):
        raise ProtocolError("non-finite number")
    return v


def decode(data: bytes) -> Message:
    if len(data) < _HEADER.size or data[:4] != MAGIC:
        raise ProtocolError("not a game packet")
    try:
        kind = MsgType(data[4])
    except ValueError:
        raise ProtocolError(f"unknown message type {data[4]}") from None

    r = _Reader(data)
    msg: Message
    match kind:
        case MsgType.CONNECT_REQUEST:
            msg = ConnectRequest(r.u16(), r.string(), r.string())
        case MsgType.CONNECT_ACCEPT:
            msg = ConnectAccept(r.u32(), r.u32(), r.string(), r.string(), r.u16())
        case MsgType.CONNECT_REJECT:
            msg = ConnectReject(r.string())
        case MsgType.CLIENT_INPUT:
            ack_tick, first_seq, ping = r.u32(), r.u32(), r.u32()
            orders = tuple(_order(r) for _ in range(r.u8()))
            msg = ClientInput(ack_tick, first_seq, orders, ping)
        case MsgType.SNAPSHOT:
            tick, last_seq, ping_echo, ping_held = r.u32(), r.u32(), r.u32(), r.u16()
            units = tuple(r.unit_state() for _ in range(r.u16()))
            projectiles = tuple(r.projectile_state() for _ in range(r.u16()))
            events = tuple(r.event_state() for _ in range(r.u8()))
            abilities = tuple(r.ability_state() for _ in range(r.u8()))
            respawn_in = r.f32()
            statuses = tuple(r.status_state() for _ in range(r.u8()))
            powerups = tuple(r.powerup_state() for _ in range(r.u8()))
            me = SelfState(abilities, respawn_in, statuses)
            msg = Snapshot(
                tick, last_seq, units, projectiles, events, me, powerups, ping_echo, ping_held
            )
        case MsgType.SCOREBOARD:
            tick = r.u32()
            players = tuple(r.player_info() for _ in range(r.u8()))
            msg = Scoreboard(tick, players, tuple(r.kill_info() for _ in range(r.u8())))
        case MsgType.SERVER_QUERY:
            msg = ServerQuery(r.u32())
        case MsgType.SERVER_INFO:
            msg = ServerInfo(r.u32(), r.u32(), r.u16(), r.string(), r.string(), r.u16(), r.u16())
        case MsgType.DISCONNECT:
            msg = Disconnect(r.string())
    r.end()
    return msg


def _order(r: _Reader) -> Order:
    kind = r.u8()
    if kind == OrderKind.MOVE:
        return MoveOrder(Vec2(r.f32(), r.f32()))
    if kind == OrderKind.STOP:
        return StopOrder()
    if kind == OrderKind.ATTACK:
        return AttackOrder(r.u32())
    if kind == OrderKind.CAST:
        return CastOrder(r.u8(), Vec2(r.f32(), r.f32()))
    if kind == OrderKind.ATTACK_MOVE:
        return AttackMoveOrder(Vec2(r.f32(), r.f32()))
    raise ProtocolError(f"unknown order kind {kind}")
