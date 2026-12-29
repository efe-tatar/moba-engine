import struct

import pytest

from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    MAGIC,
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    Disconnect,
    Message,
    MoveOrder,
    MsgType,
    ProtocolError,
    Snapshot,
    StopOrder,
    UnitState,
    decode,
    encode,
)

MESSAGES: list[Message] = [
    ConnectRequest(1, "Efe"),
    ConnectRequest(1, "ünïcødé ⚔"),
    ConnectAccept(3, 7, "test_arena", "0123456789abcdef", 30),
    ConnectReject("server is full"),
    ClientInput(120, 5, (MoveOrder(Vec2(1.5, 2.25)), StopOrder(), MoveOrder(Vec2(0, 0)))),
    ClientInput(0, 1, ()),
    Snapshot(99, 4, (UnitState(1, 2, Vec2(3.5, 4.25), 1.5), UnitState(2, 0, Vec2(0, 0), 0))),
    Snapshot(1, 0, ()),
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
    data = MAGIC + bytes([MsgType.CLIENT_INPUT]) + struct.pack("<IIBBff", 0, 1, 1, 1, value, 1.0)
    with pytest.raises(ProtocolError, match="non-finite"):
        decode(data)


def test_oversized_packets_cannot_be_encoded() -> None:
    units = tuple(UnitState(i, 0, Vec2(0, 0), 0) for i in range(100))
    with pytest.raises(ProtocolError, match="exceeds"):
        encode(Snapshot(1, 0, units))
