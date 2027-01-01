import math
from dataclasses import replace

import pytest

from moba_client.interpolation import SnapshotBuffer
from moba_client.session import ClientSession, SessionState
from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    ClientInput,
    ConnectAccept,
    ConnectReject,
    ConnectRequest,
    MoveOrder,
    Snapshot,
    UnitState,
    decode,
    encode,
)


def snap(tick: int, x: float, facing: float = 0.0, last_seq: int = 0) -> Snapshot:
    return Snapshot(tick, last_seq, (UnitState(1, 0, 1, 0, Vec2(x, 0), facing, 100, 100),))


# --- Interpolation ------------------------------------------------------------------------


def test_blends_between_snapshots() -> None:
    buf = SnapshotBuffer(tick_rate=30, delay_ticks=1.0)
    buf.add(snap(10, 0.0))
    buf.add(snap(11, 1.0))
    buf.render_tick = 10.25
    (unit,) = buf.units()
    assert unit.pos.x == pytest.approx(0.25)


def test_does_not_go_past_the_newest_snapshot() -> None:
    buf = SnapshotBuffer()
    buf.add(snap(10, 0.0))
    buf.add(snap(11, 1.0))
    buf.render_tick = 50.0
    assert buf.units()[0].pos.x == 1.0


def test_old_and_duplicate_snapshots_are_ignored() -> None:
    buf = SnapshotBuffer()
    buf.add(snap(10, 0.0))
    buf.add(snap(9, 5.0))
    buf.add(snap(10, 5.0))
    assert buf.latest == snap(10, 0.0)


def test_facing_turns_the_short_way_round() -> None:
    buf = SnapshotBuffer()
    buf.add(snap(10, 0.0, facing=math.pi - 0.1))
    buf.add(snap(11, 0.0, facing=-math.pi + 0.1))
    buf.render_tick = 10.5
    facing = buf.units()[0].facing
    assert abs(abs(facing) - math.pi) < 1e-6  # through pi, not through 0


def test_display_time_settles_behind_the_newest_snapshot() -> None:
    buf = SnapshotBuffer(tick_rate=30, delay_ticks=3.0)
    tick = 100
    for _ in range(300):  # 5 s at 60 fps, a snapshot every other frame
        tick += 1 if _ % 2 == 0 else 0
        buf.add(snap(tick, 0.0))
        buf.advance(1 / 60)
    assert buf.render_tick is not None
    assert tick - buf.render_tick == pytest.approx(3.0, abs=0.6)


# --- Session ------------------------------------------------------------------------------


def accepted_session() -> ClientSession:
    session = ClientSession("Efe", now=0.0)
    session.outgoing(0.0)
    session.receive(encode(ConnectAccept(1, 1, "test_arena", "x", 30)), 0.1)
    return session


def test_connect_request_is_retried_then_gives_up() -> None:
    session = ClientSession("Efe", now=0.0)
    assert isinstance(decode(session.outgoing(0.0)[0]), ConnectRequest)
    assert session.outgoing(0.1) == []
    assert len(session.outgoing(0.6)) == 1
    session.outgoing(11.0)
    assert session.state is SessionState.CLOSED
    assert session.close_reason == "could not reach the server"


def test_rejection_closes_the_session() -> None:
    session = ClientSession("Efe", now=0.0)
    session.receive(encode(ConnectReject("server is full")), 0.1)
    assert session.state is SessionState.CLOSED
    assert session.close_reason == "refused: server is full"


def test_orders_are_resent_until_confirmed() -> None:
    session = accepted_session()
    session.order(MoveOrder(Vec2(1, 1)))
    session.order(MoveOrder(Vec2(2, 2)))
    first = decode(session.outgoing(0.2)[0])
    assert isinstance(first, ClientInput)
    assert first.orders == (MoveOrder(Vec2(1, 1)), MoveOrder(Vec2(2, 2)))
    assert (first.ack_tick, first.first_seq) == (0, 1)

    session.receive(encode(snap(5, 0.0, last_seq=1)), 0.25)  # server confirms order 1
    second = decode(session.outgoing(0.3)[0])
    assert isinstance(second, ClientInput)
    assert second.orders == (MoveOrder(Vec2(2, 2)),)
    assert (second.ack_tick, second.first_seq) == (5, 2)


def test_new_order_is_sent_right_away() -> None:
    session = accepted_session()
    session.outgoing(0.2)
    assert session.outgoing(0.21) == []  # nothing new, too soon for a heartbeat
    session.order(MoveOrder(Vec2(1, 1)))
    assert len(session.outgoing(0.21)) == 1


def test_silent_server_means_connection_lost() -> None:
    session = accepted_session()
    session.outgoing(6.0)
    assert session.state is SessionState.CLOSED
    assert session.close_reason == "connection lost"


def test_ping_is_the_round_trip_minus_the_time_the_server_held_the_input() -> None:
    session = accepted_session()
    sent = decode(session.outgoing(1.000)[0])
    assert isinstance(sent, ClientInput) and sent.ping == 1000
    reply = replace(snap(1, 0.0), ping_echo=sent.ping, ping_held_ms=20)
    session.receive(encode(reply), 1.050)  # 50 ms later, 20 of them spent on the server
    assert session.ping_ms == pytest.approx(30)
    reply = replace(snap(2, 0.0), ping_echo=sent.ping, ping_held_ms=40)
    session.receive(encode(reply), 1.080)  # the same input, echoed again: still 40 ms
    assert session.ping_ms == pytest.approx(31)  # smoothed towards it


def test_snapshots_without_an_echo_leave_the_ping_unknown() -> None:
    session = accepted_session()
    session.receive(encode(snap(1, 0.0)), 0.5)
    assert session.ping_ms is None
