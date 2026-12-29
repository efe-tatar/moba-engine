"""On-screen information built from rectangles (no text rendering yet)."""

import math
from collections.abc import Callable

from moba_client.interpolation import UnitView
from moba_client.render.camera import Camera
from moba_client.render.renderer import RGBA, Decal, Rect
from moba_shared.effects import Visual
from moba_shared.game_data import GameData
from moba_shared.protocol import (
    UNIT_EMPOWERED,
    UNIT_HASTED,
    UNIT_SLOWED,
    EventState,
    SelfState,
)
from moba_shared.units import EventKind

BAR_W, BAR_H, RES_H = 64.0, 7.0, 4.0
HEAD_HEIGHT = 1.45
STRUCTURE_HEAD_HEIGHT = 4.1
STRUCTURE_BAR_W = 104.0
SLOT_SIZE, SLOT_GAP = 54.0, 8.0
BACKGROUND: RGBA = (0.05, 0.05, 0.07, 0.75)
MY_HEALTH: RGBA = (0.35, 0.85, 0.30, 1.0)
ENEMY_HEALTH: RGBA = (0.90, 0.25, 0.22, 1.0)
ALLY_HEALTH: RGBA = (0.30, 0.62, 0.95, 1.0)
GLOWING_EVENTS: dict[int, float] = {Visual.FLAME: 2.2, Visual.EMBER: 2.6}
"""Event decals that glow (bloom), and how much."""
EVENT_COLORS: dict[int, tuple[float, float, float]] = {
    Visual.FLAME: (1.0, 0.55, 0.12),
    Visual.EMBER: (1.0, 0.35, 0.10),
    Visual.SHOCKWAVE: (0.75, 0.88, 1.0),
}
STATUS_RINGS: tuple[tuple[int, float, tuple[float, float, float]], ...] = (
    (UNIT_SLOWED, 0.62, (0.35, 0.55, 1.0)),
    (UNIT_HASTED, 0.70, (1.0, 1.0, 0.75)),
    (UNIT_EMPOWERED, 0.48, (1.0, 0.55, 0.15)),
)
"""flag, ring radius, colour"""


def hex_color(text: str, alpha: float = 1.0) -> RGBA:
    return (int(text[1:3], 16) / 255, int(text[3:5], 16) / 255, int(text[5:7], 16) / 255, alpha)


def is_structure(u: UnitView, data: GameData) -> bool:
    return 0 < u.kind <= len(data.unit_kinds) and data.unit_kinds[u.kind - 1] in data.structures


def unit_bars(
    camera: Camera,
    units: list[UnitView],
    me: int | None,
    data: GameData,
    w: int,
    h: int,
    height_of: Callable[[UnitView], float] | None = None,
) -> list[Rect]:
    """Health (and resource) bars above every living unit: green for you, blue for allies."""
    my_team = next((u.team for u in units if u.id == me), None)
    rects: list[Rect] = []
    for u in units:
        if u.dead:
            continue
        structure = is_structure(u, data)
        head = STRUCTURE_HEAD_HEIGHT if structure else HEAD_HEIGHT
        bar_w = STRUCTURE_BAR_W if structure else BAR_W
        base = height_of(u) if height_of else 0.0
        screen = camera.to_screen(u.pos, base + head, w, h)
        if screen is None:
            continue
        x, y = screen[0] - bar_w / 2, screen[1] - BAR_H
        total_h = BAR_H + RES_H * len(u.resources)
        rects.append(Rect(x - 1, y - 1, bar_w + 2, total_h + 2, BACKGROUND))
        fill = u.health / max(1, u.max_health)
        color = ENEMY_HEALTH
        if u.id == me:
            color = MY_HEALTH
        elif u.team == my_team:
            color = ALLY_HEALTH
        rects.append(Rect(x, y, bar_w * fill, BAR_H, color))
        for i, r in enumerate(u.resources):
            res_color = hex_color(data.resources[data.resource_ids[r.resource]].color)
            fill = r.value / max(1, r.max)
            rects.append(Rect(x, y + BAR_H + RES_H * i, bar_w * fill, RES_H, res_color))
    return rects


def ability_bar(
    me: SelfState, my_unit: UnitView | None, data: GameData, w: int, h: int
) -> list[Rect]:
    """The ability slots at the bottom of the screen, with cooldowns."""
    slots = me.abilities
    total = len(slots) * SLOT_SIZE + (len(slots) - 1) * SLOT_GAP
    x0, y = (w - total) / 2, h - SLOT_SIZE - 24
    pools = {data.resource_ids[r.resource]: r.value for r in my_unit.resources} if my_unit else {}
    rects: list[Rect] = []
    for i, slot in enumerate(slots):
        x = x0 + i * (SLOT_SIZE + SLOT_GAP)
        ability = data.abilities[data.ability_ids[slot.ability]]
        affordable = all(pools.get(res, 0) >= cost for res, cost in ability.cost.items())
        ready = slot.cooldown_left <= 0
        rects.append(Rect(x - 2, y - 2, SLOT_SIZE + 4, SLOT_SIZE + 4, BACKGROUND))
        face: RGBA = (0.85, 0.55, 0.20, 1.0) if affordable else (0.25, 0.30, 0.55, 1.0)
        rects.append(Rect(x, y, SLOT_SIZE, SLOT_SIZE, face))
        if not ready and slot.cooldown_total > 0:
            left = min(1.0, slot.cooldown_left / slot.cooldown_total)
            rects.append(Rect(x, y, SLOT_SIZE, SLOT_SIZE * left, (0.0, 0.0, 0.0, 0.65)))
    return rects


def death_overlay(me: SelfState, w: int, h: int, respawn_total: float) -> list[Rect]:
    if me.respawn_in <= 0:
        return []
    progress = 1.0 - me.respawn_in / respawn_total if respawn_total > 0 else 1.0
    bar_w = 320.0
    x, y = (w - bar_w) / 2, h * 0.4
    return [
        Rect(0, 0, w, h, (0.08, 0.08, 0.12, 0.45)),
        Rect(x - 2, y - 2, bar_w + 4, 14, BACKGROUND),
        Rect(x, y, bar_w * max(0.0, min(1.0, progress)), 10, (0.85, 0.85, 0.90, 1.0)),
    ]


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


def event_decals(events: list[tuple[EventState, float]]) -> list[Decal]:
    decals: list[Decal] = []
    for e, age in events:
        progress = age / e.duration if e.duration > 0 else 1.0
        x, z = e.pos.x, e.pos.y
        if e.kind == EventKind.WARNING:
            decals.append(Decal(x, z, e.radius, (1.0, 0.25, 0.15), 0.9, 0.06))
            decals.append(Decal(x, z, e.radius * progress, (1.0, 0.25, 0.15), 0.35, 0.0, 1.0))
            continue
        color = EVENT_COLORS.get(e.visual, (1.0, 1.0, 1.0))
        fade = 1.0 - progress
        half = e.angle / 2 if e.angle < math.tau - 1e-3 else math.pi
        glow = GLOWING_EVENTS.get(e.visual, 1.0)
        decals.append(Decal(x, z, e.radius, color, 0.75 * fade, 0.1, 0.6, e.direction, half, glow))
    return decals
