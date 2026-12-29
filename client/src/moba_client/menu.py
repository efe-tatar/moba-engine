"""The start menu and the in-game pause menu: layout, input and drawing, without OpenGL.

`MenuModel` holds what the player typed and picked. `layout` places every widget for a
window size; the same boxes are used to draw and to hit-test clicks, so they always agree.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto

import glfw

from moba_client.discovery import FoundServer
from moba_client.hud import DIM, GOLD, PANEL_LIGHT, TEXT, TRIM, TRIM_DARK, Painter
from moba_client.render import font
from moba_client.render.renderer import RGBA
from moba_client.settings import MAX_ADDRESS_LENGTH, MAX_NAME_LENGTH, Settings, parse_address
from moba_shared.constants import DEFAULT_PORT

DOUBLE_CLICK = 0.35
"""Seconds between two clicks on a server row that count as a double click."""
SERVER_ROWS = 6
ERROR: RGBA = (1.0, 0.45, 0.40, 1.0)
HOVER: RGBA = (0.22, 0.20, 0.16, 0.95)
SELECTED: RGBA = (0.30, 0.25, 0.14, 0.95)
BUTTON: RGBA = (0.42, 0.31, 0.16, 1.0)
BUTTON_HOVER: RGBA = (0.56, 0.42, 0.22, 1.0)

type Box = tuple[float, float, float, float]
"""x, y, width, height in framebuffer pixels."""
type PortraitFn = Callable[[str | None, int, bool], int]


class Field(Enum):
    NAME = auto()
    ADDRESS = auto()


@dataclass(frozen=True, slots=True)
class HeroChoice:
    id: str
    name: str
    abilities: tuple[tuple[str, str], ...] = ()
    """(ability id, which is also its icon's name; ability name) per slot."""


@dataclass(frozen=True, slots=True)
class Join:
    host: str
    port: int


@dataclass(frozen=True, slots=True)
class Quit:
    pass


@dataclass(frozen=True, slots=True)
class Cancel:
    """Stop connecting."""


type MenuAction = Join | Quit | Cancel


def _inside(box: Box, x: float, y: float) -> bool:
    return box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]


def _scale(height: int) -> tuple[float, int, int]:
    unit = height / 720
    big = max(1, round(2 * unit))
    return unit, big, max(1, big - 1)


class MenuModel:
    def __init__(self, settings: Settings, heroes: list[HeroChoice]) -> None:
        """heroes: in the order they are shown."""
        self.heroes = heroes
        self.name = settings.name[:MAX_NAME_LENGTH]
        self.address = settings.address[:MAX_ADDRESS_LENGTH]
        ids = [h.id for h in heroes]
        self.hero = ids.index(settings.hero) if settings.hero in ids else 0
        self.focus: Field | None = Field.NAME if not self.name else None
        self.servers: list[FoundServer] = []
        self.selected: tuple[str, int] | None = None
        self.status = ""
        self.status_is_error = False
        self.connecting = False
        self._last_click: tuple[tuple[str, int], float] | None = None

    @property
    def hero_id(self) -> str:
        return self.heroes[self.hero].id if self.heroes else ""

    def settings(self) -> Settings:
        return Settings(self.name.strip(), self.hero_id, self.address.strip())

    def show_error(self, message: str) -> None:
        self.status, self.status_is_error, self.connecting = message, True, False

    # --- layout ---------------------------------------------------------------------------

    def layout(self, width: int, height: int) -> dict[str, Box]:
        unit, _, _ = _scale(height)
        boxes: dict[str, Box] = {}
        lx, top = 60 * unit, 150 * unit
        left_w, panel_h = 440 * unit, 440 * unit
        boxes["left"] = (lx, top, left_w, panel_h)
        boxes["name"] = (lx + 16 * unit, top + 44 * unit, left_w - 32 * unit, 38 * unit)
        card_w, card_h, gap = 128 * unit, 158 * unit, 12 * unit
        for i in range(len(self.heroes)):
            col, row = i % 3, i // 3
            x = lx + 16 * unit + col * (card_w + gap)
            y = top + 130 * unit + row * (card_h + gap)
            boxes[f"hero:{i}"] = (x, y, card_w, card_h)
        right_w = 560 * unit
        rx = width - 60 * unit - right_w
        boxes["right"] = (rx, top, right_w, panel_h)
        row_h = 36 * unit
        for i in range(SERVER_ROWS):
            y = top + 46 * unit + i * row_h
            boxes[f"server:{i}"] = (rx + 16 * unit, y, right_w - 32 * unit, row_h - 4 * unit)
        field_y = top + 46 * unit + SERVER_ROWS * row_h + 44 * unit
        join_w = 130 * unit
        boxes["address"] = (rx + 16 * unit, field_y, right_w - 48 * unit - join_w, 38 * unit)
        boxes["join"] = (rx + right_w - 16 * unit - join_w, field_y, join_w, 38 * unit)
        boxes["quit"] = (lx, height - 90 * unit, 150 * unit, 42 * unit)
        return boxes

    # --- input ----------------------------------------------------------------------------

    def click(self, x: float, y: float, width: int, height: int, now: float) -> MenuAction | None:
        boxes = self.layout(width, height)
        self.focus = None
        for key in ("name", "address"):
            if _inside(boxes[key], x, y):
                self.focus = Field.NAME if key == "name" else Field.ADDRESS
                return None
        if _inside(boxes["join"], x, y):
            return Cancel() if self.connecting else self.join()
        if _inside(boxes["quit"], x, y):
            return Quit()
        for i in range(len(self.heroes)):
            if _inside(boxes[f"hero:{i}"], x, y):
                self.hero = i
                return None
        for i, server in enumerate(self.servers[:SERVER_ROWS]):
            if _inside(boxes[f"server:{i}"], x, y):
                return self._click_server(server, now)
        return None

    def _click_server(self, server: FoundServer, now: float) -> MenuAction | None:
        host, port = server.address
        self.selected = server.address
        self.address = host if port == DEFAULT_PORT else f"{host}:{port}"
        last = self._last_click
        self._last_click = (server.address, now)
        if last is not None and last[0] == server.address and now - last[1] <= DOUBLE_CLICK:
            self._last_click = None
            return self.join()
        return None

    def type_text(self, text: str) -> None:
        if self.focus is None:
            return
        clean = "".join(ch for ch in text if ch.isprintable() and ch not in "\r\n\t")
        if self.focus is Field.NAME:
            self.name = (self.name + clean)[:MAX_NAME_LENGTH]
        else:
            self.address = (self.address + clean.replace(" ", ""))[:MAX_ADDRESS_LENGTH]
            self.selected = None

    def key(self, key: int, mods: int = 0) -> MenuAction | None:
        if key == glfw.KEY_ESCAPE:
            if self.connecting:
                return Cancel()
            self.focus = None
        elif key in (glfw.KEY_ENTER, glfw.KEY_KP_ENTER):
            return None if self.connecting else self.join()
        elif key == glfw.KEY_TAB:
            self.focus = Field.ADDRESS if self.focus is Field.NAME else Field.NAME
        elif key == glfw.KEY_BACKSPACE:
            self._backspace(whole_word=bool(mods & glfw.MOD_CONTROL))
        elif key in (glfw.KEY_LEFT, glfw.KEY_RIGHT) and self.focus is None and self.heroes:
            step = -1 if key == glfw.KEY_LEFT else 1
            self.hero = (self.hero + step) % len(self.heroes)
        return None

    def _backspace(self, whole_word: bool) -> None:
        if self.focus is Field.NAME:
            self.name = _erase(self.name, whole_word)
        elif self.focus is Field.ADDRESS:
            self.address = _erase(self.address, whole_word)
            self.selected = None

    def join(self) -> MenuAction | None:
        if not self.name.strip():
            self.show_error("Type your name first.")
            self.focus = Field.NAME
            return None
        address = parse_address(self.address, DEFAULT_PORT)
        if address is None:
            self.show_error("That address does not look right (host or host:port).")
            self.focus = Field.ADDRESS
            return None
        self.status, self.status_is_error, self.connecting = (
            f"Connecting to {address[0]}:{address[1]}...", False, True,
        )  # fmt: skip
        return Join(*address)

    # --- drawing --------------------------------------------------------------------------

    def draw(
        self,
        p: Painter,
        width: int,
        height: int,
        mouse: tuple[float, float],
        now: float,
        portrait: PortraitFn,
    ) -> None:
        unit, big, small = _scale(height)
        boxes = self.layout(width, height)
        p.rect(0, 0, width, height, (0.02, 0.03, 0.08, 0.45))  # dim the scenery behind
        p.text("MOBA", 60 * unit, 28 * unit, big * 4, GOLD)
        p.text("A small arena brawler", 62 * unit, 28 * unit + 40 * big, big, DIM)

        lx, ly, lw, lh = boxes["left"]
        p.frame(lx, ly, lw, lh)
        p.text("Your name", lx + 16 * unit, ly + 14 * unit, big, DIM)
        self._field(p, boxes["name"], self.name, Field.NAME, now, height)
        p.text("Hero", lx + 16 * unit, ly + 100 * unit, big, DIM)
        for i, hero in enumerate(self.heroes):
            self._hero_card(p, boxes[f"hero:{i}"], hero, i, mouse, portrait, height)
        if self.heroes:
            self._abilities(p, self.heroes[self.hero], lx + 16 * unit, ly + 306 * unit, height)

        rx, ry, rw, rh = boxes["right"]
        p.frame(rx, ry, rw, rh)
        p.text("Servers on your network", rx + 16 * unit, ry + 14 * unit, big, DIM)
        if not self.servers:
            dots = "." * (1 + int(now * 2) % 3)
            p.text(f"Looking for servers{dots}", rx + 26 * unit, ry + 56 * unit, big, DIM)
        for i, server in enumerate(self.servers[:SERVER_ROWS]):
            self._server_row(p, boxes[f"server:{i}"], server, mouse, height)
        ax, ay, _, _ = boxes["address"]
        p.text("Address (host or host:port)", ax, ay - 26 * unit, big, DIM)
        self._field(p, boxes["address"], self.address, Field.ADDRESS, now, height)
        self._button(p, boxes["join"], "Cancel" if self.connecting else "Join", mouse, height)
        if self.status:
            color = ERROR if self.status_is_error else TEXT
            p.text(self.status, ax, ay + 50 * unit, big, color)

        self._button(p, boxes["quit"], "Quit", mouse, height)
        hint = "Enter: join   Tab: next field   F11: full screen"
        p.text_right(hint, width - 60 * unit, height - 70 * unit, small, DIM)

    def _field(
        self, p: Painter, box: Box, text: str, field: Field, now: float, height: int
    ) -> None:
        unit, big, _ = _scale(height)
        x, y, w, h = box
        focused = self.focus is field
        p.rect(x - 2, y - 2, w + 4, h + 4, TRIM if focused else TRIM_DARK)
        p.rect(x, y, w, h, PANEL_LIGHT)
        ty = y + (h - font.GLYPH_HEIGHT * big) / 2
        tw = p.text(text, x + 10 * unit, ty, big)
        if focused and int(now * 2) % 2 == 0:  # blinking caret
            p.rect(x + 12 * unit + tw, ty, max(2.0, 2 * unit), font.GLYPH_HEIGHT * big, GOLD)

    def _hero_card(
        self,
        p: Painter,
        box: Box,
        hero: HeroChoice,
        index: int,
        mouse: tuple[float, float],
        portrait: PortraitFn,
        height: int,
    ) -> None:
        unit, big, _ = _scale(height)
        x, y, w, h = box
        chosen = index == self.hero
        border = GOLD if chosen else (TRIM if _inside(box, *mouse) else TRIM_DARK)
        p.rect(x - 3, y - 3, w + 6, h + 6, border)
        p.rect(x, y, w, h, SELECTED if chosen else PANEL_LIGHT)
        size = w - 12 * unit
        p.image(portrait(hero.id, 0, chosen), x + 6 * unit, y + 6 * unit, size, size)
        p.text_center(hero.name, x + w / 2, y + h - 26 * unit, big, GOLD if chosen else TEXT)

    def _abilities(self, p: Painter, hero: HeroChoice, x: float, y: float, height: int) -> None:
        """The chosen hero's abilities, two per row."""
        unit, big, _ = _scale(height)
        p.text("Abilities", x, y, big, DIM)
        size, col_w, row_h = 34 * unit, 204 * unit, 44 * unit
        for i, (ability_id, ability_name) in enumerate(hero.abilities[:4]):
            ix = x + (i % 2) * col_w
            iy = y + 28 * unit + (i // 2) * row_h
            p.rect(ix - 2, iy - 2, size + 4, size + 4, TRIM_DARK)
            p.rect(ix, iy, size, size, PANEL_LIGHT)
            p.icon(ability_id, ix, iy, size)
            ty = iy + (size - font.GLYPH_HEIGHT * big) / 2
            p.text(ability_name, ix + size + 10 * unit, ty, big)

    def _server_row(
        self, p: Painter, box: Box, server: FoundServer, mouse: tuple[float, float], height: int
    ) -> None:
        unit, big, _ = _scale(height)
        x, y, w, h = box
        if server.address == self.selected:
            p.rect(x, y, w, h, SELECTED)
        elif _inside(box, *mouse):
            p.rect(x, y, w, h, HOVER)
        color = TEXT if server.compatible else DIM
        ty = y + (h - font.GLYPH_HEIGHT * big) / 2
        p.text(server.name, x + 10 * unit, ty, big, GOLD if server.compatible else DIM)
        p.text(server.map_name, x + 220 * unit, ty, big, color)
        if server.compatible:
            p.text(f"{server.players}/{server.max_players}", x + 370 * unit, ty, big, color)
            p.text_right(f"{server.ping_ms} ms", x + w - 10 * unit, ty, big, DIM)
        else:
            p.text_right("other version", x + w - 10 * unit, ty, big, ERROR)

    def _button(
        self, p: Painter, box: Box, label: str, mouse: tuple[float, float], height: int
    ) -> None:
        _, big, _ = _scale(height)
        x, y, w, h = box
        p.rect(x - 2, y - 2, w + 4, h + 4, TRIM_DARK)
        p.rect(x, y, w, h, BUTTON_HOVER if _inside(box, *mouse) else BUTTON)
        p.rect(x, y, w, max(2.0, h * 0.08), (1.0, 1.0, 1.0, 0.12))
        p.text_center(label, x + w / 2, y + (h - font.GLYPH_HEIGHT * big) / 2, big)


def _erase(text: str, whole_word: bool) -> str:
    if not whole_word:
        return text[:-1]
    trimmed = text.rstrip()
    cut = max(trimmed.rfind(" "), trimmed.rfind("."), trimmed.rfind(":"))
    return trimmed[: cut + 1] if cut >= 0 else ""


# --- pause menu (Esc in a game) ------------------------------------------------------------


class PauseChoice(Enum):
    RESUME = auto()
    LEAVE = auto()
    QUIT = auto()


PAUSE_LABELS = {
    PauseChoice.RESUME: "Resume",
    PauseChoice.LEAVE: "Leave game",
    PauseChoice.QUIT: "Quit to desktop",
}


def pause_layout(width: int, height: int) -> dict[PauseChoice, Box]:
    unit, _, _ = _scale(height)
    w, h, gap = 260 * unit, 44 * unit, 12 * unit
    top = height / 2 - (len(PAUSE_LABELS) * (h + gap)) / 2
    return {
        choice: ((width - w) / 2, top + i * (h + gap), w, h)
        for i, choice in enumerate(PAUSE_LABELS)
    }


def pause_click(x: float, y: float, width: int, height: int) -> PauseChoice | None:
    return next((c for c, box in pause_layout(width, height).items() if _inside(box, x, y)), None)


def draw_pause(p: Painter, width: int, height: int, mouse: tuple[float, float]) -> None:
    unit, big, _ = _scale(height)
    boxes = pause_layout(width, height)
    p.rect(0, 0, width, height, (0.02, 0.02, 0.05, 0.55))
    first = next(iter(boxes.values()))
    last = list(boxes.values())[-1]
    pad = 20 * unit
    title_h = font.GLYPH_HEIGHT * big + 16 * unit
    p.frame(first[0] - pad, first[1] - pad - title_h, first[2] + 2 * pad,
            last[1] + last[3] - first[1] + 2 * pad + title_h)  # fmt: skip
    p.text_center("Paused", width / 2, first[1] - title_h - 4 * unit, big, GOLD)
    for choice, (x, y, w, h) in boxes.items():
        hover = _inside((x, y, w, h), *mouse)
        p.rect(x - 2, y - 2, w + 4, h + 4, TRIM_DARK)
        p.rect(x, y, w, h, BUTTON_HOVER if hover else BUTTON)
        label = PAUSE_LABELS[choice]
        p.text_center(label, x + w / 2, y + (h - font.GLYPH_HEIGHT * big) / 2, big)
