"""HUD pieces that run without a GPU: font, UI atlas, icons and the HUD layout."""

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from moba_client import hud
from moba_client.feedback import Feedback
from moba_client.icons import ICON_SIZE, load_icons, parse_icon
from moba_client.interpolation import UnitView
from moba_client.render import font
from moba_client.render.camera import Camera
from moba_client.render.renderer import Rect
from moba_client.render.ui_atlas import UiAtlas
from moba_shared.data_reader import DataError, Table
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.protocol import (
    AbilityState,
    EventState,
    KillInfo,
    PlayerInfo,
    ResourceState,
    Scoreboard,
    SelfState,
)
from moba_shared.units import EventKind

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)
MANA = DATA.resource_ids.index("mana")
YUSUF = DATA.unit_kinds.index("yusuf") + 1
ATLAS = UiAtlas(load_icons(DATA_DIR))
SPIT = DATA.ability_ids.index("yusuf_fire_spit")
RAIN = DATA.ability_ids.index("yusuf_ember_rain")


def yusuf(unit_id: int, team: int = 0, health: int = 600, mana: int = 400) -> UnitView:
    resources = (ResourceState(MANA, mana, 400),)
    return UnitView(unit_id, team, Vec2(5, 5), 0, YUSUF, False, 0, health, 600, resources)


def hud_input(**changes: object) -> hud.HudInput:
    camera = Camera()
    camera.target = Vec2(5, 5)
    state = hud.HudInput(
        width=1280,
        height=720,
        data=DATA,
        camera=camera,
        units=[yusuf(1, health=300), yusuf(2, team=1)],
        me=SelfState((AbilityState(SPIT, 2.5, 5.0), AbilityState(RAIN, 0.0, 40.0))),
        my_unit=1,
        my_player=1,
        tick=90 * 30,
        tick_rate=30,
        scoreboard=Scoreboard(
            90 * 30,
            (
                PlayerInfo(1, 1, 0, YUSUF, 2, 1, 3, 0.0, "Efe"),
                PlayerInfo(2, 2, 1, YUSUF, 1, 2, 0, 0.0, "Büşra"),
            ),
            (KillInfo(90 * 30 - 30, 1, 2),),
        ),
        teams=2,
        key_labels=("A", "Z", "E", "R"),
        mouse=(0.0, 0.0),
        show_scoreboard=False,
        height_of=lambda _u: 0.0,
        portrait=lambda _kind, team, _live: 10 + team,
    )
    return dataclasses.replace(state, **changes)  # pyright: ignore[reportArgumentType]


def glyphs_of(rects: list[Rect], ch: str) -> int:
    uv = ATLAS.glyph(ch)
    return sum(1 for r in rects if r.uv == uv)


# --- font -----------------------------------------------------------------------------------


def test_every_glyph_fits_the_cell() -> None:
    for ch, bitmap in font.GLYPHS.items():
        assert bitmap.shape[0] == font.GLYPH_HEIGHT, ch
        assert bitmap.any(), ch


def test_names_with_turkish_letters_need_no_fallback() -> None:
    for ch in "Zalim Büşra ÇĞİÖŞÜ çğıöşü 0123456789 / : %":
        assert ch == " " or ch in font.GLYPHS, ch


def test_text_width_and_wrapping() -> None:
    assert font.text_width("") == 0
    assert font.text_width("ab", 2) == 2 * font.text_width("ab")
    assert font.text_width("i") < font.text_width("m")  # proportional
    lines = font.wrap("one two three four five six", font.text_width("one two three"))
    assert lines[0] == "one two three"
    assert all(font.text_width(line) <= font.text_width("one two three") for line in lines)


# --- atlas and icons ------------------------------------------------------------------------


def test_every_ability_has_an_icon_in_the_atlas() -> None:
    for ability_id in DATA.abilities:
        uv = ATLAS.icon(ability_id)
        assert uv is not None, ability_id
        assert all(0.0 <= v <= 1.0 for v in uv)


def test_unknown_characters_draw_the_fallback() -> None:
    assert ATLAS.glyph("\u2603") == ATLAS.glyph(font.FALLBACK)


def test_glyphs_are_white_with_alpha() -> None:
    u0, v0, u1, v1 = ATLAS.glyph("A")
    size = ATLAS.image.shape[0]
    patch = ATLAS.image[round(v0 * size) : round(v1 * size), round(u0 * size) : round(u1 * size)]
    lit = patch[..., 3] == 255
    assert lit.any() and (patch[lit][:, :3] == 255).all()


def test_icon_files_are_checked() -> None:
    rows = "\n".join(["a" * ICON_SIZE] * ICON_SIZE)
    good = parse_icon(Table({"pixels": rows, "palette": {"a": "#ff0000"}}, "t"))
    assert good.shape == (ICON_SIZE, ICON_SIZE, 4)
    assert tuple(good[0, 0]) == (255, 0, 0, 255)
    with pytest.raises(DataError, match="palette"):
        parse_icon(Table({"pixels": rows, "palette": {"b": "#ff0000"}}, "t"))
    with pytest.raises(DataError, match="16x16"):
        parse_icon(Table({"pixels": "aa", "palette": {"a": "#ff0000"}}, "t"))
    assert np.count_nonzero(good[..., 3]) == ICON_SIZE * ICON_SIZE


# --- layout ---------------------------------------------------------------------------------


def test_cooldowns_sweep_and_show_the_seconds_left() -> None:
    rects = hud.build_hud(hud_input(), ATLAS)
    sweeps = [r.sweep for r in rects if r.sweep > 0]
    assert sweeps == [0.5]  # Fire Spit: 2.5 of 5 seconds left; Ember Rain is ready
    assert glyphs_of(rects, "3") >= 1  # "3" seconds (2.5 rounded up)


def test_hovering_an_ability_shows_its_tooltip() -> None:
    plain = hud.build_hud(hud_input(), ATLAS)
    slots = [r for r in plain if r.uv == ATLAS.icon("yusuf_fire_spit")]
    (icon,) = slots
    hovered = hud.build_hud(hud_input(mouse=(icon.x + 5, icon.y + 5)), ATLAS)
    assert len(hovered) > len(plain) + 50  # name, details and description text


def test_live_portrait_of_my_hero() -> None:
    rects = hud.build_hud(hud_input(), ATLAS)
    assert [r.texture for r in rects if r.texture] == [10]  # team 0's live portrait


def test_scoreboard_lists_every_player_with_a_portrait() -> None:
    rects = hud.build_hud(hud_input(show_scoreboard=True), ATLAS)
    portraits = sorted(r.texture for r in rects if r.texture)
    assert portraits == [10, 10, 11]  # my live one, then one per scoreboard row


def test_kill_feed_forgets_old_kills() -> None:
    fresh = hud.build_hud(hud_input(), ATLAS)
    old = hud.build_hud(hud_input(tick=90 * 30 + 30 * 30), ATLAS)
    assert glyphs_of(fresh, ">") == 2  # "Efe  >  Büşra" (text and its shadow)
    assert glyphs_of(old, ">") == 0


def test_names_float_over_players() -> None:
    rects = hud.build_hud(hud_input(), ATLAS)
    assert glyphs_of(rects, "ş") >= 2  # Büşra's name tag (and the kill feed)


def test_death_overlay_counts_down() -> None:
    alive = hud.build_hud(hud_input(), ATLAS)
    dead = hud.build_hud(hud_input(me=SelfState((), 2.5)), ATLAS)
    assert glyphs_of(dead, "R") > glyphs_of(alive, "R")  # "Respawning in 3"


def test_bars_for_living_units() -> None:
    p = hud.Painter(ATLAS)
    hud.unit_bars(p, hud_input(), None)
    (mine,) = [r for r in p.rects if r.color == hud.MY_HEALTH]
    (enemy,) = [r for r in p.rects if r.color == hud.ENEMY_HEALTH]
    assert mine.w == hud.BAR_W / 2  # half health
    assert enemy.w == hud.BAR_W


def test_warning_grows_as_the_hit_approaches() -> None:
    event = EventState(1, 10, EventKind.WARNING, 0, Vec2(3, 3), 2.0, 0, 6.28, 1.0)
    early = hud.event_decals([(event, 0.25)])
    late = hud.event_decals([(event, 0.75)])
    assert early[-1].radius < late[-1].radius  # the filling disc


def test_bars_show_the_lost_chunk_and_notches() -> None:
    feedback = Feedback()
    feedback.trail = {1: 600.0}
    p = hud.Painter(ATLAS)
    hud.unit_bars(p, hud_input(feedback=feedback), None)
    assert any(r.color == hud.LOST_HEALTH for r in p.rects)
    notches = [r for r in p.rects if r.color == hud.BAR_BACK and r.w < 2]
    assert len(notches) == 2 * 5  # two 600-health units, a notch every 100


def test_damage_numbers_rise_over_the_unit() -> None:
    feedback = Feedback()
    feedback.update([yusuf(2, team=1)], 0.0, 0.016)
    feedback.update([yusuf(2, team=1, health=400)], 0.1, 0.016)
    early, late = hud.Painter(ATLAS), hud.Painter(ATLAS)
    hud.floating_numbers(early, hud_input(feedback=feedback, now=0.1))
    hud.floating_numbers(late, hud_input(feedback=feedback, now=0.5))
    assert early.rects and late.rects
    assert min(r.y for r in late.rects) < min(r.y for r in early.rects)
