"""The HUD: everything drawn over the world, built as a list of screen quads.

Pure layout code (no OpenGL), so it can be tested: `build_hud` turns what the player
should see into Rects that the renderer draws in order.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from moba_client.feedback import NUMBER_TIME, Feedback
from moba_client.interpolation import UnitView
from moba_client.render import font
from moba_client.render.camera import Camera
from moba_client.render.renderer import RGBA, TEAM_COLORS, Decal, Rect, team_color
from moba_client.render.ui_atlas import UiAtlas
from moba_shared.effects import Visual
from moba_shared.game_data import GameData
from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    UNIT_EMPOWERED,
    UNIT_HASTED,
    UNIT_SLOWED,
    UNIT_STUNNED,
    EventState,
    PlayerInfo,
    Scoreboard,
    SelfState,
)
from moba_shared.simulation import ATTACK_MOVE_REACH
from moba_shared.units import EventKind

HEAD_HEIGHT = 1.45
STRUCTURE_HEAD_HEIGHT = 4.1
BAR_W, BAR_H, RES_H = 64.0, 7.0, 4.0
STRUCTURE_BAR_W = 104.0
MINION_HEAD_HEIGHT = 1.05
MINION_BAR_W, MINION_BAR_H = 34.0, 4.0
KILL_FEED_SECONDS = 8.0
KILL_FEED_LINES = 5

PANEL: RGBA = (0.07, 0.07, 0.09, 0.90)
PANEL_LIGHT: RGBA = (0.13, 0.13, 0.16, 0.95)
TRIM: RGBA = (0.64, 0.50, 0.29, 1.0)
TRIM_DARK: RGBA = (0.27, 0.21, 0.13, 1.0)
TEXT: RGBA = (0.94, 0.92, 0.87, 1.0)
DIM: RGBA = (0.62, 0.61, 0.58, 1.0)
GOLD: RGBA = (1.0, 0.83, 0.45, 1.0)
BAR_BACK: RGBA = (0.03, 0.03, 0.04, 0.92)
SHADOW: RGBA = (0.0, 0.0, 0.0, 0.7)
MY_HEALTH: RGBA = (0.35, 0.80, 0.30, 1.0)
ENEMY_HEALTH: RGBA = (0.88, 0.25, 0.22, 1.0)
ALLY_HEALTH: RGBA = (0.30, 0.60, 0.95, 1.0)
COOLDOWN: RGBA = (0.0, 0.0, 0.0, 0.68)
NO_RESOURCE: RGBA = (0.10, 0.16, 0.42, 0.55)
DEAD: RGBA = (0.2, 0.2, 0.2, 0.6)
LOST_HEALTH: RGBA = (1.0, 0.93, 0.78, 0.9)
SHIELD: RGBA = (0.90, 0.92, 0.96, 1.0)
DAMAGE_NUMBER: RGBA = (1.0, 0.95, 0.85, 1.0)
HURT_NUMBER: RGBA = (1.0, 0.38, 0.32, 1.0)
HEAL_NUMBER: RGBA = (0.45, 1.0, 0.45, 1.0)
PING_GOOD: RGBA = (0.45, 0.90, 0.40, 1.0)
PING_FAIR: RGBA = (1.0, 0.80, 0.30, 1.0)
PING_BAD: RGBA = (1.0, 0.35, 0.30, 1.0)
PING_FAIR_MS = 60
PING_BAD_MS = 120
SILENCE_WARNING = 1.0
"""Seconds without a word from the server before the HUD says so."""
ATTACK_MOVE_COLOR = (1.0, 0.35, 0.25)
BIG_HIT = 150
"""Hits this big get bigger numbers."""
WARNING_COLOR = (1.0, 0.22, 0.12)
TURRET_RANGE_COLOR = (1.0, 0.30, 0.22)
TURRET_RANGE_MARGIN = 3.0
"""An enemy turret's range shows once you are this close to its edge."""
TURRET_RANGE_LINE = 0.14
"""Width of that circle's line, in cells."""
TEAM_NAMES = ("Blue", "Red", "Green", "Orange", "Purple", "Cyan", "Pink")
EVENT_COLORS: dict[int, tuple[float, float, float]] = {
    Visual.FLAME: (1.0, 0.55, 0.12),
    Visual.EMBER: (1.0, 0.35, 0.10),
    Visual.SHOCKWAVE: (0.75, 0.88, 1.0),
    Visual.ORB_PULSE: (0.80, 0.50, 1.0),
    Visual.ORB_ZONE: (0.70, 0.55, 1.0),
    Visual.ORB_COLLAPSE: (0.90, 0.32, 1.0),
    Visual.PICKUP: (1.0, 0.92, 0.6),
}
GLOWING_EVENTS: dict[int, float] = {
    Visual.FLAME: 2.2,
    Visual.EMBER: 2.6,
    Visual.ORB_PULSE: 1.8,
    Visual.ORB_COLLAPSE: 2.4,
    Visual.PICKUP: 2.0,
}
"""Event decals that glow (bloom), and how much."""
STATUS_RINGS: tuple[tuple[int, float, tuple[float, float, float]], ...] = (
    (UNIT_SLOWED, 0.62, (0.35, 0.55, 1.0)),
    (UNIT_HASTED, 0.70, (1.0, 1.0, 0.75)),
    (UNIT_EMPOWERED, 0.48, (1.0, 0.55, 0.15)),
)
"""flag, ring radius, colour"""

type PortraitFn = Callable[[str | None, int, bool], int]
"""(hero id, team, live) -> texture handle; see Renderer.portrait."""


def hex_color(text: str, alpha: float = 1.0) -> RGBA:
    return (int(text[1:3], 16) / 255, int(text[3:5], 16) / 255, int(text[5:7], 16) / 255, alpha)


def team_rgba(team: int, alpha: float = 1.0) -> RGBA:
    return (*team_color(team), alpha)


def team_name(team: int) -> str:
    return TEAM_NAMES[team % len(TEAM_NAMES)] if team < len(TEAM_COLORS) else f"Team {team}"


def kind_id(u_kind: int, data: GameData) -> str | None:
    return data.unit_kinds[u_kind - 1] if 0 < u_kind <= len(data.unit_kinds) else None


def is_structure(u: UnitView, data: GameData) -> bool:
    return kind_id(u.kind, data) in data.structures


def is_minion(u: UnitView, data: GameData) -> bool:
    return kind_id(u.kind, data) in data.minions


def head_height(u: UnitView, data: GameData) -> float:
    """How far above a unit's feet its health bar sits."""
    if is_structure(u, data):
        return STRUCTURE_HEAD_HEIGHT
    return MINION_HEAD_HEIGHT if is_minion(u, data) else HEAD_HEIGHT


def kind_name(u_kind: int, data: GameData) -> str:
    kid = kind_id(u_kind, data)
    if kid in data.heroes:
        return data.heroes[kid].name
    if kid in data.structures:
        return data.structures[kid].name
    if kid in data.dummies:
        return data.dummies[kid].name
    if kid in data.minions:
        return data.minions[kid].name
    return "?"


class Painter:
    """Collects quads; knows the UI atlas, so it can draw text and icons."""

    def __init__(self, atlas: UiAtlas) -> None:
        self.atlas = atlas
        self.rects: list[Rect] = []

    def rect(self, x: float, y: float, w: float, h: float, color: RGBA, sweep: float = 0.0) -> None:
        self.rects.append(Rect(x, y, w, h, color, sweep=sweep))

    def frame(
        self, x: float, y: float, w: float, h: float, fill: RGBA = PANEL, border: float = 2.0
    ) -> None:
        """A panel with a dark outer line and a brass inner trim."""
        self.rect(x - border * 2, y - border * 2, w + border * 4, h + border * 4, TRIM_DARK)
        self.rect(x - border, y - border, w + border * 2, h + border * 2, TRIM)
        self.rect(x, y, w, h, fill)

    def text(
        self, text: str, x: float, y: float, scale: int, color: RGBA = TEXT, shadow: bool = True
    ) -> float:
        """Draw text with its top-left corner at (x, y); returns its width."""
        if shadow:
            self._glyphs(text, x + scale, y + scale, scale, (*SHADOW[:3], SHADOW[3] * color[3]))
        self._glyphs(text, x, y, scale, color)
        return font.text_width(text, scale)

    def text_center(self, text: str, cx: float, y: float, scale: int, color: RGBA = TEXT) -> None:
        self.text(text, cx - font.text_width(text, scale) / 2, y, scale, color)

    def text_right(self, text: str, right: float, y: float, scale: int, color: RGBA = TEXT) -> None:
        self.text(text, right - font.text_width(text, scale), y, scale, color)

    def icon(self, name: str, x: float, y: float, size: float, tint: RGBA = TEXT) -> bool:
        uv = self.atlas.icon(name)
        if uv is None:
            return False
        self.rects.append(Rect(x, y, size, size, (1.0, 1.0, 1.0, tint[3]), uv))
        return True

    def image(self, handle: int, x: float, y: float, w: float, h: float) -> None:
        """A portrait texture (rendered upside down by OpenGL, hence the flipped v)."""
        self.rects.append(Rect(x, y, w, h, (1.0, 1.0, 1.0, 1.0), (0.0, 1.0, 1.0, 0.0), handle))

    def bar(
        self, x: float, y: float, w: float, h: float, fill: float, color: RGBA, label: str = ""
    ) -> None:
        self.rect(x, y, w, h, BAR_BACK)
        self.rect(x, y, w * max(0.0, min(1.0, fill)), h, color)
        self.rect(x, y, w * max(0.0, min(1.0, fill)), max(1.0, h * 0.25), (1, 1, 1, 0.18))
        if label:
            scale = max(1, int(h // font.GLYPH_HEIGHT))
            self.text_center(label, x + w / 2, y + (h - font.GLYPH_HEIGHT * scale) / 2, scale)

    def _glyphs(self, text: str, x: float, y: float, scale: int, color: RGBA) -> None:
        pen = x
        for ch in text:
            if ch != " ":
                g = font.glyph(ch)
                gw, gh = g.shape[1] * scale, g.shape[0] * scale
                self.rects.append(Rect(pen, y, gw, gh, color, self.atlas.glyph(ch)))
            pen += font.advance(ch) * scale


@dataclass(slots=True)
class HudInput:
    """Everything the HUD shows, gathered by the game loop each frame."""

    width: int
    height: int
    data: GameData
    camera: Camera
    units: list[UnitView]
    me: SelfState | None
    my_unit: int | None
    my_player: int | None
    tick: int
    tick_rate: int
    scoreboard: Scoreboard | None
    teams: int
    """The map's team count; 0 = free-for-all."""
    key_labels: tuple[str, ...]
    """Label of each ability key on the player's keyboard layout, in slot order."""
    mouse: tuple[float, float]
    """Cursor position in framebuffer pixels."""
    show_scoreboard: bool
    height_of: Callable[[UnitView], float]
    portrait: PortraitFn
    feedback: Feedback | None = None
    now: float = 0.0
    """Clock the feedback was updated with."""
    names: dict[int, str] = field(default_factory=dict[int, str])
    """Unit id -> player name (filled in by build_hud from the scoreboard)."""
    ping_ms: float | None = None
    """Round trip to the server, None until measured."""
    silent_for: float = 0.0
    """Seconds since the server was last heard from."""


def build_hud(hud: HudInput, atlas: UiAtlas) -> list[Rect]:
    p = Painter(atlas)
    players = hud.scoreboard.players if hud.scoreboard else ()
    hud.names = {pl.unit_id: pl.name for pl in players}
    my_unit = next((u for u in hud.units if u.id == hud.my_unit), None)
    unit_bars(p, hud, my_unit)
    floating_numbers(p, hud)
    if hud.me is not None:
        bottom_panel(p, hud, my_unit)
        death_overlay(p, hud)
    top_bar(p, hud, players)
    kill_feed(p, hud)
    connection(p, hud)
    if hud.show_scoreboard:
        scoreboard(p, hud, players)
    return p.rects


def _scale(hud: HudInput) -> tuple[float, int, int]:
    """(pixel unit, text scale, small text scale) for this window size."""
    unit = hud.height / 720
    big = max(1, round(2 * unit))
    return unit, big, max(1, big - 1)


# --- over the world -------------------------------------------------------------------------


def unit_bars(p: Painter, hud: HudInput, my_unit: UnitView | None) -> None:
    """Health (and resource) bars over every living unit: green you, blue allies, red foes."""
    unit, _, _ = _scale(hud)
    size = max(1.0, unit)  # bars grow with the window, never shrink below their base size
    name_scale = max(1, round(1.5 * unit))
    data, w, h = hud.data, hud.width, hud.height
    for u in hud.units:
        if u.dead:
            continue
        minion = is_minion(u, data)
        bar_w = (
            STRUCTURE_BAR_W if is_structure(u, data) else MINION_BAR_W if minion else BAR_W
        ) * size
        bar_h, res_h = (MINION_BAR_H if minion else BAR_H) * size, RES_H * size
        head = head_height(u, data)
        screen = hud.camera.to_screen(u.pos, hud.height_of(u) + head, w, h)
        if screen is None:
            continue
        x, y = screen[0] - bar_w / 2, screen[1] - bar_h
        total_h = bar_h + res_h * len(u.resources)
        p.rect(x - 1, y - 1, bar_w + 2, total_h + 2, BAR_BACK)
        color = ENEMY_HEALTH
        if u.id == hud.my_unit:
            color = MY_HEALTH
        elif my_unit is not None and u.team == my_unit.team:
            color = ALLY_HEALTH
        top = max(1, u.max_health, u.health + u.shield)  # a shield can overfill the bar
        trail = hud.feedback.trail.get(u.id, u.health) if hud.feedback else u.health
        if trail > u.health:  # the chunk just lost, draining away
            p.rect(x, y, bar_w * min(1.0, trail / top), bar_h, LOST_HEALTH)
        health_w = bar_w * u.health / top
        p.rect(x, y, health_w, bar_h, color)
        if u.shield > 0:
            p.rect(x + health_w, y, bar_w * u.shield / top, bar_h, SHIELD)
        p.rect(x, y, health_w, max(1.0, bar_h * 0.25), (1, 1, 1, 0.18))
        if minion:
            continue  # a small bar, nothing more: there are a lot of them
        _ticks(p, x, y, bar_w, bar_h, top)
        for i, r in enumerate(u.resources):
            res_color = hex_color(data.resources[data.resource_ids[r.resource]].color)
            fill = r.value / max(1, r.max)
            p.rect(x, y + bar_h + res_h * i, bar_w * fill, res_h, res_color)
        name = hud.names.get(u.id)
        if name:
            p.text_center(name, screen[0], y - font.GLYPH_HEIGHT * name_scale - 4, name_scale)
        status = _status_label(u.flags)
        if status:
            label, label_color = status
            p.text_center(label, screen[0], y + total_h + 4, name_scale, label_color)


def _ticks(p: Painter, x: float, y: float, w: float, h: float, max_health: int) -> None:
    """A notch every 100 health (every 500 on big bars), so amounts can be read at a glance."""
    step = 100 if max_health <= 1500 else 500
    for value in range(step, max_health, step):
        tx = x + w * value / max_health
        major = value % 1000 == 0
        p.rect(tx, y, max(1.0, w / 96), h if major else h * 0.6, BAR_BACK)


def _status_label(flags: int) -> tuple[str, RGBA] | None:
    if flags & UNIT_STUNNED:
        return "Stunned", (1.0, 0.86, 0.30, 1.0)
    if flags & UNIT_SLOWED:
        return "Slowed", (0.55, 0.72, 1.0, 1.0)
    return None


def floating_numbers(p: Painter, hud: HudInput) -> None:
    """Damage (and heals) rising from the units that took them."""
    if hud.feedback is None:
        return
    unit, big, _ = _scale(hud)
    where = {u.id: u for u in hud.units}
    for n in hud.feedback.numbers:
        u = where.get(n.unit)
        if u is None:
            continue
        age = (hud.now - n.born) / NUMBER_TIME
        head = head_height(u, hud.data)
        screen = hud.camera.to_screen(u.pos, hud.height_of(u) + head, hud.width, hud.height)
        if screen is None:
            continue
        if n.heal:
            color = HEAL_NUMBER
        elif n.unit == hud.my_unit:
            color = HURT_NUMBER
        else:
            color = DAMAGE_NUMBER
        alpha = 1.0 if age < 0.6 else max(0.0, (1.0 - age) / 0.4)
        scale = big + 1 if n.amount >= BIG_HIT else big
        text = f"+{n.amount}" if n.heal else str(n.amount)
        x = screen[0] + n.lane * 14 * unit
        y = screen[1] - 54 * unit - age * 40 * unit  # starts above the name tag
        p.text_center(text, x, y, scale, (*color[:3], alpha))


# --- bottom: portrait, abilities, bars --------------------------------------------------------


def bottom_panel(p: Painter, hud: HudInput, my_unit: UnitView | None) -> None:
    me = hud.me
    assert me is not None
    unit, _, small = _scale(hud)
    data = hud.data
    portrait, slot, gap, pad = 92 * unit, 54 * unit, 7 * unit, 9 * unit
    abilities_w = 4 * slot + 3 * gap
    panel_w = pad + portrait + pad + abilities_w + pad
    panel_h = pad + slot + 24 * unit + 16 * unit + 4 * unit + 11 * unit + pad
    x0 = (hud.width - panel_w) / 2
    y0 = hud.height - panel_h - 12 * unit
    p.frame(x0, y0, panel_w, panel_h)

    # Portrait: the hero's own model, live, on a team-tinted backdrop.
    px, py = x0 + pad, y0 + (panel_h - portrait) / 2
    team = my_unit.team if my_unit else 0
    tint = team_color(team)
    p.rect(px - 2, py - 2, portrait + 4, portrait + 4, TRIM)
    p.rect(px, py, portrait, portrait, (tint[0] * 0.35, tint[1] * 0.35, tint[2] * 0.35, 1.0))
    p.rect(px, py + portrait * 0.55, portrait, portrait * 0.45, (0.0, 0.0, 0.0, 0.25))
    if my_unit is not None:
        p.image(hud.portrait(kind_id(my_unit.kind, data), team, True), px, py, portrait, portrait)
        if my_unit.dead:
            p.rect(px, py, portrait, portrait, DEAD)
        p.text_center(
            kind_name(my_unit.kind, data), px + portrait / 2, py + portrait - 13 * unit, small
        )

    ax = px + portrait + pad
    pools = {data.resource_ids[r.resource]: r.value for r in my_unit.resources} if my_unit else {}
    hovered: int | None = None
    for i in range(len(me.abilities)):
        sx, sy = ax + i * (slot + gap), y0 + pad
        if _ability_slot(p, hud, i, sx, sy, slot, pools, my_unit):
            hovered = i

    # Health and resource bars under the abilities.
    by = y0 + pad + slot + 24 * unit
    if my_unit is not None:
        hp = f"{my_unit.health} / {my_unit.max_health}"
        if my_unit.shield > 0:
            hp += f"  +{my_unit.shield}"
        top = max(1, my_unit.max_health, my_unit.health + my_unit.shield)
        p.bar(ax, by, abilities_w, 16 * unit, my_unit.health / top, MY_HEALTH)
        if my_unit.shield > 0:
            sx = ax + abilities_w * my_unit.health / top
            p.rect(sx, by, abilities_w * my_unit.shield / top, 16 * unit, SHIELD)
        bar_h = 16 * unit
        scale = max(1, int(bar_h // font.GLYPH_HEIGHT))
        p.text_center(hp, ax + abilities_w / 2, by + (bar_h - font.GLYPH_HEIGHT * scale) / 2, scale)
        for r in my_unit.resources[:1]:
            res = data.resources[data.resource_ids[r.resource]]
            p.bar(ax, by + 20 * unit, abilities_w, 11 * unit, r.value / max(1, r.max),
                  hex_color(res.color), f"{r.value} / {r.max}")  # fmt: skip
    _status_row(p, hud, x0, y0 - 8 * unit)
    if hovered is not None:
        _tooltip(p, hud, hovered, ax + hovered * (slot + gap) + slot / 2, y0 - 14 * unit)


def _status_row(p: Painter, hud: HudInput, x: float, bottom: float) -> None:
    """Your named buffs and debuffs, just above the panel: name, and a bar of time left."""
    me = hud.me
    if me is None or not me.statuses:
        return
    unit, big, _ = _scale(hud)
    names = hud.data.status_names
    h = 30 * unit
    for st in me.statuses:
        if not 0 <= st.name < len(names):
            continue
        name = names[st.name]
        w = font.text_width(name, big) + 20 * unit
        y = bottom - h
        p.rect(x, y, w, h, PANEL)
        p.rect(x, y, w, 2 * unit, TRIM)
        if math.isfinite(st.total) and st.total > 0:
            p.rect(x, y + h - 3 * unit, w * min(1.0, st.left / st.total), 3 * unit, TEXT)
        p.text(name, x + 10 * unit, y + (h - font.GLYPH_HEIGHT * big) / 2 - unit, big)
        x += w + 6 * unit


def _ability_slot(
    p: Painter,
    hud: HudInput,
    index: int,
    x: float,
    y: float,
    size: float,
    pools: dict[str, int],
    my_unit: UnitView | None,
) -> bool:
    """Draw one ability slot; returns True if the mouse is over it."""
    assert hud.me is not None
    unit, big, small = _scale(hud)
    data = hud.data
    state = hud.me.abilities[index]
    ability_id = data.ability_ids[state.ability]
    ability = data.abilities[ability_id]
    p.rect(x - 2, y - 2, size + 4, size + 4, TRIM)
    p.rect(x, y, size, size, PANEL_LIGHT)
    if not p.icon(ability_id, x, y, size):
        p.text_center(ability.name[:1], x + size / 2, y + size / 2 - 9 * unit, big + 1)
    affordable = all(pools.get(res, 0) >= cost for res, cost in ability.cost.items())
    dead = my_unit is None or my_unit.dead
    if state.cooldown_left > 0 and state.cooldown_total > 0:
        left = min(1.0, state.cooldown_left / state.cooldown_total)
        p.rect(x, y, size, size, COOLDOWN, sweep=left)
        seconds = state.cooldown_left
        label = f"{seconds:.1f}" if seconds < 1 else f"{math.ceil(seconds)}"
        p.text_center(label, x + size / 2, y + size / 2 - font.GLYPH_HEIGHT * big / 2, big)
    elif dead:
        p.rect(x, y, size, size, DEAD)
    elif not affordable:
        p.rect(x, y, size, size, NO_RESOURCE)

    # Key label in the top-left corner, cost under the slot.
    key = hud.key_labels[index] if index < len(hud.key_labels) else ""
    kw = font.text_width(key, small) + 6 * unit
    kh = font.GLYPH_HEIGHT * small + 3 * unit
    p.rect(x - 2, y - 2, kw, kh, TRIM_DARK)
    p.text(key, x - 2 + 3 * unit, y - 2 + 1.5 * unit, small, GOLD)
    for res, cost in ability.cost.items():
        color = hex_color(data.resources[res].color) if res in data.resources else TEXT
        if not affordable:
            color = (*color[:3], 0.6)
        p.text_center(f"{cost:g}", x + size / 2, y + size + 4 * unit, big, color)
        break  # one cost per slot fits; the tooltip lists them all
    mx, my = hud.mouse
    return x <= mx <= x + size and y <= my <= y + size


def _tooltip(p: Painter, hud: HudInput, index: int, cx: float, bottom: float) -> None:
    assert hud.me is not None
    unit, big, small = _scale(hud)
    data = hud.data
    ability = data.abilities[data.ability_ids[hud.me.abilities[index].ability]]
    width = 300 * unit
    pad = 10 * unit
    lines = font.wrap(ability.description, int(width - 2 * pad), small)
    cost = ", ".join(
        f"{c:g} {data.resources[r].name.lower() if r in data.resources else r}"
        for r, c in ability.cost.items()
    )
    details = (
        f"Cost {cost}   Cooldown {ability.cooldown:g}s"
        if cost
        else (f"Cooldown {ability.cooldown:g}s")
    )
    line_h = (font.GLYPH_HEIGHT + 3) * small
    height = (
        pad + font.GLYPH_HEIGHT * big + 6 * unit + line_h + 6 * unit + line_h * len(lines) + pad
    )
    x = min(max(cx - width / 2, 8), hud.width - width - 8)
    y = bottom - height
    p.frame(x, y, width, height)
    p.text(ability.name, x + pad, y + pad, big, GOLD)
    ty = y + pad + font.GLYPH_HEIGHT * big + 6 * unit
    p.text(details, x + pad, ty, small, DIM)
    ty += line_h + 6 * unit
    for line in lines:
        p.text(line, x + pad, ty, small)
        ty += line_h


def death_overlay(p: Painter, hud: HudInput) -> None:
    assert hud.me is not None
    if hud.me.respawn_in <= 0:
        return
    _, big, _ = _scale(hud)
    p.rect(0, 0, hud.width, hud.height, (0.06, 0.06, 0.10, 0.45))
    seconds = math.ceil(hud.me.respawn_in)
    p.text_center(f"Respawning in {seconds}", hud.width / 2, hud.height * 0.38, big + 1)


# --- top: team scores, clock, own score, kill feed -------------------------------------------


def _clock(hud: HudInput) -> str:
    seconds = hud.tick // max(1, hud.tick_rate)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def top_bar(p: Painter, hud: HudInput, players: tuple[PlayerInfo, ...]) -> None:
    unit, big, small = _scale(hud)
    clock = _clock(hud)
    y = 10 * unit
    if hud.teams >= 2:
        kills = [sum(pl.kills for pl in players if pl.team == t) for t in range(hud.teams)]
        cell = 54 * unit
        clock_w = font.text_width(clock, big) + 24 * unit
        width = clock_w + cell * hud.teams
        x = (hud.width - width) / 2
        height = 30 * unit
        p.frame(x, y, width, height)
        left = hud.teams // 2
        cx = x
        for t in range(hud.teams):
            if t == left:
                p.text_center(clock, cx + clock_w / 2, y + (height - 9 * big) / 2, big, DIM)
                cx += clock_w
            p.rect(
                cx + 4 * unit, y + 4 * unit, cell - 8 * unit, height - 8 * unit, team_rgba(t, 0.85)
            )
            p.text_center(str(kills[t]), cx + cell / 2, y + (height - 9 * big) / 2, big)
            cx += cell
    else:
        width = font.text_width(clock, big) + 24 * unit
        p.frame((hud.width - width) / 2, y, width, 30 * unit)
        p.text_center(clock, hud.width / 2, y + (30 * unit - 9 * big) / 2, big, DIM)

    me = next((pl for pl in players if pl.player_id == hud.my_player), None)
    if me is not None:
        score = f"{me.kills} / {me.deaths} / {me.assists}"
        label = "K / D / A"
        w = max(font.text_width(score, big), font.text_width(label, small)) + 20 * unit
        x = hud.width - w - 12 * unit
        p.frame(x, y, w, 40 * unit)
        p.text_center(label, x + w / 2, y + 5 * unit, small, DIM)
        p.text_center(score, x + w / 2, y + 17 * unit, big)


def connection(p: Painter, hud: HudInput) -> None:
    """Top left: the ping, coloured by how it feels; a warning when the server goes quiet."""
    unit, small, _ = _scale(hud)  # the larger text size: it must read at a glance
    if hud.silent_for >= SILENCE_WARNING:
        text, color = f"No reply from the server for {hud.silent_for:.0f} s", PING_BAD
    elif hud.ping_ms is None:
        text, color = "Ping ...", DIM
    else:
        ms = round(hud.ping_ms)
        color = PING_GOOD if ms < PING_FAIR_MS else PING_FAIR if ms < PING_BAD_MS else PING_BAD
        text = f"Ping {ms} ms"
    dot = font.GLYPH_HEIGHT * small
    height = dot + 10 * unit
    width = dot + 8 * unit + font.text_width(text, small) + 18 * unit
    x, y = 12 * unit, 10 * unit
    p.rect(x, y, width, height, PANEL)
    p.rect(x + 8 * unit, y + 5 * unit, dot, dot, color)
    p.text(text, x + 8 * unit + dot + 8 * unit, y + 5 * unit, small, TEXT)


def kill_feed(p: Painter, hud: HudInput) -> None:
    """Recent kills under the score, newest at the top, fading out."""
    if hud.scoreboard is None:
        return
    unit, small, _ = _scale(hud)  # the larger text size: it must read at a glance
    by_unit = {u.id: u for u in hud.units}
    y = 64 * unit
    shown = 0
    for kill in reversed(hud.scoreboard.kills):
        age = (hud.tick - kill.tick) / max(1, hud.tick_rate)
        if age > KILL_FEED_SECONDS or shown >= KILL_FEED_LINES:
            continue
        alpha = min(1.0, (KILL_FEED_SECONDS - age) / 1.5)
        killer, victim = by_unit.get(kill.killer), by_unit.get(kill.victim)
        killer_name = hud.names.get(kill.killer) or (
            kind_name(killer.kind, hud.data) if killer else "?"
        )
        victim_name = hud.names.get(kill.victim, "?")
        sep = "  >  "
        line_w = font.text_width(killer_name + sep + victim_name, small) + 16 * unit
        x = hud.width - line_w - 12 * unit
        line_h = font.GLYPH_HEIGHT * small + 8 * unit
        p.rect(x, y, line_w, line_h, (*PANEL[:3], PANEL[3] * alpha))
        ty = y + 4 * unit
        tx = x + 8 * unit
        kc = team_rgba(killer.team, alpha) if killer else (*TEXT[:3], alpha)
        vc = team_rgba(victim.team, alpha) if victim else (*TEXT[:3], alpha)
        tx += p.text(killer_name, tx, ty, small, _readable(kc))
        tx += p.text(sep, tx, ty, small, (*DIM[:3], alpha))
        p.text(victim_name, tx, ty, small, _readable(vc))
        y += line_h + 3 * unit
        shown += 1


def _readable(c: RGBA) -> RGBA:
    """Team colours lifted towards white so they read as text on a dark panel."""
    return (0.35 + c[0] * 0.65, 0.35 + c[1] * 0.65, 0.35 + c[2] * 0.65, c[3])


# --- scoreboard (hold Tab) ---------------------------------------------------------------------


def scoreboard(p: Painter, hud: HudInput, players: tuple[PlayerInfo, ...]) -> None:
    unit, big, small = _scale(hud)
    row_h, pad = 34 * unit, 14 * unit
    width = 620 * unit
    if hud.teams >= 2:
        groups = [(t, [pl for pl in players if pl.team == t]) for t in range(hud.teams)]
    else:
        groups = [(None, sorted(players, key=lambda pl: (-pl.kills, pl.deaths, pl.player_id)))]
    header_h = 26 * unit
    rows = sum(max(1, len(g)) for _, g in groups)
    height = pad + font.GLYPH_HEIGHT * big + 10 * unit + len(groups) * (header_h + 6 * unit)
    height += rows * (row_h + 3 * unit) + pad
    x = (hud.width - width) / 2
    y = max(50 * unit, (hud.height - height) / 2 - 40 * unit)
    p.frame(x, y, width, height)
    p.text("Scoreboard", x + pad, y + pad, big, GOLD)
    p.text_right(_clock(hud), x + width - pad, y + pad, big, DIM)
    cy = y + pad + font.GLYPH_HEIGHT * big + 10 * unit
    col_hero, col_kda, col_state = x + 250 * unit, x + 430 * unit, x + width - pad
    for team, members in groups:
        p.rect(
            x + pad,
            cy,
            width - 2 * pad,
            header_h,
            team_rgba(team, 0.55) if team is not None else PANEL_LIGHT,
        )
        title = f"{team_name(team)} team" if team is not None else "Free for all"
        p.text(title, x + pad + 8 * unit, cy + (header_h - 9 * small) / 2, small)
        if team is not None:
            kills = sum(pl.kills for pl in members)
            p.text_right(
                f"{kills} kills", col_state - 8 * unit, cy + (header_h - 9 * small) / 2, small
            )
        p.text("Hero", col_hero, cy + (header_h - 9 * small) / 2, small, DIM)
        p.text("K / D / A", col_kda, cy + (header_h - 9 * small) / 2, small, DIM)
        cy += header_h + 6 * unit
        if not members:
            p.text("(nobody yet)", x + pad + 8 * unit, cy + (row_h - 9 * small) / 2, small, DIM)
            cy += row_h + 3 * unit
        for pl in members:
            _score_row(p, hud, pl, x + pad, cy, width - 2 * pad, row_h, (col_hero, col_kda))
            cy += row_h + 3 * unit


def _score_row(
    p: Painter,
    hud: HudInput,
    pl: PlayerInfo,
    x: float,
    y: float,
    w: float,
    h: float,
    columns: tuple[float, float],
) -> None:
    unit, big, _ = _scale(hud)
    mine = pl.player_id == hud.my_player
    p.rect(x, y, w, h, (0.22, 0.20, 0.15, 0.95) if mine else (0.11, 0.11, 0.13, 0.9))
    kind = kind_id(pl.kind, hud.data)
    size = h - 4 * unit
    p.rect(x + 2 * unit, y + 2 * unit, size, size, team_rgba(pl.team, 0.35))
    if kind is not None:
        p.image(hud.portrait(kind, pl.team, False), x + 2 * unit, y + 2 * unit, size, size)
    ty = y + (h - font.GLYPH_HEIGHT * big) / 2
    p.text(pl.name, x + size + 12 * unit, ty, big, GOLD if mine else TEXT)
    p.text(kind_name(pl.kind, hud.data), columns[0], ty, big, DIM)
    p.text(f"{pl.kills} / {pl.deaths} / {pl.assists}", columns[1], ty, big)
    if pl.respawn_in > 0:
        p.text_right(f"{math.ceil(pl.respawn_in)}s", x + w - 8 * unit, ty, big, ENEMY_HEALTH)


# --- ground decals for statuses and events ----------------------------------------------------


def status_decals(units: list[UnitView]) -> list[Decal]:
    """Rings at the feet of slowed, hasted and empowered units."""
    decals: list[Decal] = []
    for u in units:
        if u.dead:
            continue
        for flag, radius, color in STATUS_RINGS:
            if u.flags & flag:
                decals.append(Decal(u.pos.x, u.pos.y, radius, color, 0.8, 0.12))
    return decals


def turret_ranges(units: list[UnitView], me: UnitView | None, data: GameData) -> list[Decal]:
    """The reach of enemy turrets near you: faint as you come close, strong once inside."""
    if me is None or me.dead:
        return []
    decals: list[Decal] = []
    for u in units:
        if u.dead or u.team == me.team:
            continue
        defn = data.structures.get(kind_id(u.kind, data) or "")
        if defn is None or defn.attack is None:
            continue
        reach = defn.attack.range
        distance = me.pos.distance_to(u.pos)
        if distance > reach + TURRET_RANGE_MARGIN:
            continue
        near = 1.0 - max(0.0, distance - reach) / TURRET_RANGE_MARGIN
        line = TURRET_RANGE_LINE / reach  # decal widths are fractions of the radius
        alpha = 0.25 + 0.6 * near
        decals.append(
            Decal(u.pos.x, u.pos.y, reach, TURRET_RANGE_COLOR, alpha, line, intensity=1.4)
        )
        if distance <= reach:
            decals.append(Decal(u.pos.x, u.pos.y, reach, TURRET_RANGE_COLOR, 0.07, 0.0, 1.0))
    return decals


def event_decals(events: list[tuple[EventState, float]]) -> list[Decal]:
    decals: list[Decal] = []
    for e, age in events:
        progress = age / e.duration if e.duration > 0 else 1.0
        x, z = e.pos.x, e.pos.y
        if e.kind == EventKind.WARNING:  # loud on purpose: this is about to hurt
            pulse = 0.8 + 0.2 * math.sin(age * 20.0)
            decals.append(Decal(x, z, e.radius, WARNING_COLOR, pulse, 0.12, 0.0, intensity=1.8))
            decals.append(Decal(x, z, e.radius, WARNING_COLOR, 0.16, 0.0, 1.0))
            decals.append(
                Decal(x, z, e.radius * progress, WARNING_COLOR, 0.42, 0.0, 1.0, intensity=1.3)
            )
            continue
        color = EVENT_COLORS.get(e.visual, (1.0, 1.0, 1.0))
        if e.visual == Visual.ORB_ZONE:  # stays put, fades only at the end
            fade = min(1.0, (1.0 - progress) * 4)
            decals.append(Decal(x, z, e.radius, color, 0.7 * fade, 0.06, 0.0, intensity=1.3))
            decals.append(Decal(x, z, e.radius, color, 0.12 * fade, 0.0, 1.0))
            continue
        if e.visual == Visual.ORB_COLLAPSE:  # a ring rushing inwards
            radius = e.radius * (1.0 - 0.75 * progress)
            decals.append(
                Decal(x, z, radius, color, 0.9 * (1 - progress), 0.12, 0.3, intensity=2.4)
            )
            continue
        fade = 1.0 - progress
        half = e.angle / 2 if e.angle < math.tau - 1e-3 else math.pi
        glow = GLOWING_EVENTS.get(e.visual, 1.0)
        decals.append(Decal(x, z, e.radius, color, 0.75 * fade, 0.1, 0.6, e.direction, half, glow))
    return decals


def attack_move_decals(me: UnitView | None, cursor: Vec2 | None, data: GameData) -> list[Decal]:
    """While attack-move waits for its click: a red ring at the cursor, and around your hero
    how close an enemy must come for it to start a fight on the way."""
    decals: list[Decal] = []
    if cursor is not None:
        decals.append(Decal(cursor.x, cursor.y, 0.45, ATTACK_MOVE_COLOR, 0.9, 0.3, intensity=1.3))
    hero = data.heroes.get(kind_id(me.kind, data) or "") if me is not None else None
    if me is not None and not me.dead and hero is not None:
        reach = max(ATTACK_MOVE_REACH, hero.attack.range) + hero.radius
        decals.append(Decal(me.pos.x, me.pos.y, reach, ATTACK_MOVE_COLOR, 0.45, 0.12 / reach))
    return decals
