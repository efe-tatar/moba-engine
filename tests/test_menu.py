"""The start menu: settings, server discovery and the menu's own logic (no window needed)."""

import socket
from pathlib import Path

import glfw
import pytest

from moba_client import menu
from moba_client.discovery import FORGET_AFTER, FoundServer, ServerBrowser
from moba_client.hud import Painter
from moba_client.icons import load_icons
from moba_client.render.ui_atlas import UiAtlas
from moba_client.settings import (
    MAX_NAME_LENGTH,
    Settings,
    load_settings,
    parse_address,
    save_settings,
)
from moba_server.game_server import GameServer
from moba_shared.constants import DEFAULT_PORT, PROTOCOL_VERSION
from moba_shared.game_data import load_game_data
from moba_shared.map_data import load_map, map_file
from moba_shared.protocol import ServerInfo, ServerQuery, decode, encode

DATA = Path(__file__).parent.parent / "data"
HEROES = [
    menu.HeroChoice("yusuf", "Yusuf", (("fireball", "Fireball"),)),
    menu.HeroChoice("hooker", "Hooker"),
    menu.HeroChoice("zalim_busra", "Zalim Büşra"),
]
W, H = 1280, 720


def make_server(name: str = "Test room") -> GameServer:
    data = load_game_data(DATA)
    return GameServer("test_arena", load_map(map_file(DATA, "test_arena")), data, name=name)


def center(box: menu.Box) -> tuple[float, float]:
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def found(host: str = "10.0.0.5", port: int = DEFAULT_PORT, name: str = "Room") -> FoundServer:
    return FoundServer((host, port), name, "Sky Bridge", 1, 10, 3, True, 0.0)


# --- settings ------------------------------------------------------------------------------


def test_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "client.json"
    save_settings(path, Settings("Büşra", "hooker", "192.168.1.20:4000"))
    assert load_settings(path) == Settings("Büşra", "hooker", "192.168.1.20:4000")


@pytest.mark.parametrize("content", ["", "not json", "[1, 2]", '{"name": 5}'])
def test_broken_settings_fall_back_to_defaults(tmp_path: Path, content: str) -> None:
    path = tmp_path / "client.json"
    path.write_text(content, encoding="utf-8")
    assert load_settings(path) == Settings()
    assert load_settings(tmp_path / "missing.json") == Settings()


def test_overlong_names_are_cut(tmp_path: Path) -> None:
    path = tmp_path / "client.json"
    path.write_text('{"name": "' + "x" * 100 + '"}', encoding="utf-8")
    assert len(load_settings(path).name) == MAX_NAME_LENGTH


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("192.168.1.4", ("192.168.1.4", DEFAULT_PORT)),
        ("  myhost:4000 ", ("myhost", 4000)),
        ("", None),
        ("host:", None),
        (":4000", None),
        ("host:99999", None),
        ("host:abc", None),
        ("my host", None),
    ],
)
def test_parse_address(text: str, expected: tuple[str, int] | None) -> None:
    assert parse_address(text, DEFAULT_PORT) == expected


# --- discovery -----------------------------------------------------------------------------


def test_server_answers_a_query() -> None:
    server = make_server("Efe's room")
    (reply,) = server.receive(encode(ServerQuery(77)), ("10.0.0.9", 6000), 0.0)
    info = decode(reply[0])
    assert reply[1] == ("10.0.0.9", 6000)
    assert isinstance(info, ServerInfo)
    assert (info.nonce, info.protocol_version, info.name) == (77, PROTOCOL_VERSION, "Efe's room")
    assert (info.players, info.max_players) == (0, server.max_players)
    assert server.clients == {}  # asking does not join


def test_browser_finds_a_server_over_udp() -> None:
    server = make_server()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2.0)
    browser = ServerBrowser(targets=(sock.getsockname(),))
    try:
        browser.update(0.0)  # sends a query
        data, addr = sock.recvfrom(2048)
        for packet, to in server.receive(data, (addr[0], addr[1]), 0.0):
            sock.sendto(packet, to)
        for _ in range(100):  # the answer may take a moment to arrive
            browser.update(0.01)
            if browser.servers():
                break
        (entry,) = browser.servers()
        assert entry.name == "Test room"
        assert entry.address == sock.getsockname()
        assert entry.compatible
        browser.update(FORGET_AFTER + 1.0)  # (queries again; nobody answers this time)
        assert browser.servers() == []
    finally:
        browser.close()
        sock.close()


def test_browser_ignores_answers_it_did_not_ask_for() -> None:
    browser = ServerBrowser(targets=(("127.0.0.1", 9),))
    try:
        browser.receive(
            encode(ServerInfo(1, 2, PROTOCOL_VERSION, "x", "y", 0, 1)), ("1.2.3.4", 1), 0
        )
        browser.receive(b"garbage", ("1.2.3.4", 1), 0.0)
        assert browser.servers() == []
    finally:
        browser.close()


# --- menu ----------------------------------------------------------------------------------


def test_menu_starts_from_the_settings() -> None:
    model = menu.MenuModel(Settings("Efe", "hooker", "10.0.0.2"), HEROES)
    assert (model.name, model.hero_id, model.address) == ("Efe", "hooker", "10.0.0.2")
    assert model.focus is None
    fresh = menu.MenuModel(Settings(hero="gone"), HEROES)
    assert fresh.hero_id == "yusuf"
    assert fresh.focus is menu.Field.NAME  # no name yet: type it first


def test_typing_and_erasing() -> None:
    model = menu.MenuModel(Settings(), HEROES)
    model.type_text("Zalim Büşra\n")
    assert model.name == "Zalim Büşra"
    model.key(glfw.KEY_BACKSPACE)
    assert model.name == "Zalim Büşr"
    model.key(glfw.KEY_BACKSPACE, glfw.MOD_CONTROL)
    assert model.name == "Zalim "
    model.type_text("x" * 50)
    assert len(model.name) == MAX_NAME_LENGTH
    model.key(glfw.KEY_TAB)
    model.type_text("1.2.3.4 ")
    assert model.address == "127.0.0.11.2.3.4"  # (default address, then the typing)


def test_join_needs_a_name_and_a_valid_address() -> None:
    model = menu.MenuModel(Settings(address="10.0.0.3:4000"), HEROES)
    assert model.key(glfw.KEY_ENTER) is None
    assert model.status_is_error
    assert model.focus is menu.Field.NAME
    model.type_text("Efe")
    model.address = "bad host"
    assert model.key(glfw.KEY_ENTER) is None
    assert model.focus is menu.Field.ADDRESS
    model.address = "10.0.0.3:4000"
    assert model.key(glfw.KEY_ENTER) == menu.Join("10.0.0.3", 4000)
    assert model.connecting
    assert model.key(glfw.KEY_ESCAPE) == menu.Cancel()
    assert model.settings() == Settings("Efe", "yusuf", "10.0.0.3:4000")


def test_clicking_heroes_fields_and_buttons() -> None:
    model = menu.MenuModel(Settings("Efe"), HEROES)
    boxes = model.layout(W, H)
    assert model.click(*center(boxes["hero:2"]), W, H, 0.0) is None
    assert model.hero_id == "zalim_busra"
    model.click(*center(boxes["address"]), W, H, 0.0)
    assert model.focus is menu.Field.ADDRESS
    model.click(5, 5, W, H, 0.0)
    assert model.focus is None
    assert model.click(*center(boxes["join"]), W, H, 0.0) == menu.Join("127.0.0.1", DEFAULT_PORT)
    assert model.click(*center(boxes["join"]), W, H, 0.0) == menu.Cancel()  # now "Cancel"
    assert model.click(*center(boxes["quit"]), W, H, 0.0) == menu.Quit()


def test_arrow_keys_pick_heroes_when_not_typing() -> None:
    model = menu.MenuModel(Settings("Efe"), HEROES)
    model.key(glfw.KEY_LEFT)
    assert model.hero_id == "zalim_busra"
    model.key(glfw.KEY_RIGHT)
    assert model.hero_id == "yusuf"


def test_clicking_a_server_fills_the_address_and_double_click_joins() -> None:
    model = menu.MenuModel(Settings("Efe"), HEROES)
    model.servers = [found("10.0.0.5"), found("10.0.0.6", 4000)]
    row = center(model.layout(W, H)["server:1"])
    assert model.click(*row, W, H, 0.0) is None
    assert model.address == "10.0.0.6:4000"
    assert model.click(*row, W, H, 1.0) is None  # too slow for a double click
    assert model.click(*row, W, H, 1.2) == menu.Join("10.0.0.6", 4000)


def test_layout_fits_the_screen() -> None:
    model = menu.MenuModel(Settings(), HEROES)
    for w, h in ((1280, 720), (1920, 1080), (2560, 1440)):
        for name, (x, y, bw, bh) in model.layout(w, h).items():
            assert x >= 0 and x + bw <= w and y >= 0 and y + bh <= h, name


def test_menu_and_pause_draw() -> None:
    model = menu.MenuModel(Settings("Efe"), HEROES)
    model.servers = [found(), FoundServer(("10.0.0.7", 1), "Old", "x", 0, 2, 9, False, 0)]
    model.show_error("Could not reach the server.")
    asked: list[tuple[str | None, int, bool]] = []

    def portrait(kind: str | None, team: int, live: bool) -> int:
        asked.append((kind, team, live))
        return 1

    painter = Painter(UiAtlas(load_icons(DATA)))
    model.draw(painter, W, H, (0.0, 0.0), 0.0, portrait)
    assert len(painter.rects) > 100
    assert ("yusuf", 0, True) in asked  # the chosen hero moves
    assert ("hooker", 0, False) in asked
    pause = Painter(UiAtlas(load_icons(DATA)))
    menu.draw_pause(pause, W, H, (0.0, 0.0))
    resume = center(menu.pause_layout(W, H)[menu.PauseChoice.RESUME])
    assert menu.pause_click(*resume, W, H) is menu.PauseChoice.RESUME
    assert menu.pause_click(0, 0, W, H) is None
