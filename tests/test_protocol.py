import math
import struct

import pytest

from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    MAGIC,
    UNIT_DEAD,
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
    Message,
    MoveOrder,
    MsgType,
    ProjectileState,
    ProtocolError,
    ResourceState,
    SelfState,
    ServerInfo,
    ServerQuery,
    Snapshot,
    StopOrder,
    UnitState,
    decode,
    encode,
)

MESSAGES: list[Message] = [
    ConnectRequest(2, "Efe", "yusuf"),
    ConnectRequest(2, "ünïcødé ⚔", ""),
    ConnectAccept(3, 7, "test_arena", "0123456789abcdef", 30),
    ConnectReject("server is full"),
    ClientInput(120, 5, (MoveOrder(Vec2(1.5, 2.25)), StopOrder(), MoveOrder(Vec2(0, 0)))),
    ClientInput(3, 9, (AttackOrder(42), CastOrder(3, Vec2(7.5, 1.25)))),
    ClientInput(0, 1, ()),
    ClientInput(7, 2, (AttackMoveOrder(Vec2(12.5, 3.75)),), ping=0xFFFFFFFF),
    Snapshot(
        99,
        4,
        (
            UnitState(
                1,
                2,
                1,
                UNIT_STUNNED | UNIT_SLOWED,
                Vec2(3.5, 4.25),
                math.pi / 2,  # a whole number of facing steps
                550,
                600,
                (ResourceState(1, 300, 400),),
            ),
            UnitState(2, 0, 0, UNIT_DEAD, Vec2(0, 0), 0, 0, 600),
            UnitState(3, 1, 3, 0, Vec2(1, 1), 0, 400, 540, (), shield=160, action=0x83),
        ),
        (ProjectileState(7, 1, 1, Vec2(2.5, 2.5)),),
        (EventState(8, 98, 1, 3, Vec2(1, 2), 2.25, 0.5, 1.25, 0.5),),
        SelfState((AbilityState(2, 1.5, 5.0), AbilityState(0, 0.0, 8.0)), 3.25),
    ),
    Snapshot(1, 0, ()),
    Snapshot(2, 0, (), ping_echo=123456, ping_held_ms=12),
    ServerQuery(0xDEADBEEF),
    ServerInfo(7, 123456, 5, "Efe's room", "Sky Bridge", 3, 10),
    Disconnect("quit"),
]


@pytest.mark.parametrize("msg", MESSAGES)
def test_round_trip(msg: Message) -> None:
    assert decode(encode(msg)) == msg


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"MOB",
        b"XXXX\x01\x01\x00",  # wrong magic
        MAGIC + b"\xff",  # unknown type
        MAGIC + bytes([MsgType.CONNECT_REQUEST]) + b"\x01",  # truncated
        encode(Disconnect("bye")) + b"extra",  # trailing bytes
        MAGIC + bytes([MsgType.DISCONNECT]) + b"\x02\xff\xfe",  # invalid UTF-8
        MAGIC + bytes([MsgType.CLIENT_INPUT]) + struct.pack("<IIBB", 0, 1, 1, 9),  # bad order
    ],
)
def test_malformed_packets_are_rejected(data: bytes) -> None:
    with pytest.raises(ProtocolError):
        decode(data)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_coordinates_are_rejected(value: float) -> None:
    data = (
        MAGIC + bytes([MsgType.CLIENT_INPUT]) + struct.pack("<IIIBBff", 0, 1, 0, 1, 1, value, 1.0)
    )
    with pytest.raises(ProtocolError, match="non-finite"):
        decode(data)


def test_oversized_packets_cannot_be_encoded() -> None:
    units = tuple(UnitState(i, 0, 0, 0, Vec2(0, 0), 0, 1, 1) for i in range(100))
    with pytest.raises(ProtocolError, match="exceeds"):
        encode(Snapshot(1, 0, units))


def test_unit_positions_and_facing_are_rounded_to_small_steps() -> None:
    unit = UnitState(1, 1, 1, 0, Vec2(10.01, 3.333), 1.0, 100, 100)
    decoded = decode(encode(Snapshot(1, 0, (unit,))))
    assert isinstance(decoded, Snapshot)
    (got,) = decoded.units
    assert got.pos.x == pytest.approx(10.01, abs=1 / 128)
    assert got.pos.y == pytest.approx(3.333, abs=1 / 128)
    assert got.facing == pytest.approx(1.0, abs=math.pi / 256)
