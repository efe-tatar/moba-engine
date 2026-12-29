from pathlib import Path

from moba_client import hud
from moba_client.interpolation import UnitView
from moba_client.render.camera import Camera
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.protocol import AbilityState, EventState, ResourceState, SelfState
from moba_shared.units import EventKind

DATA = load_game_data(Path(__file__).parent.parent / "data")
MANA = DATA.resource_ids.index("mana")


def yusuf(unit_id: int, health: int = 600, mana: int = 400, dead: bool = False) -> UnitView:
    resources = (ResourceState(MANA, mana, 400),)
    return UnitView(unit_id, 1, Vec2(5, 5), 0, 1, dead, 0, health, 600, resources)


def test_bars_for_living_units_only() -> None:
    camera = Camera()
    camera.target = Vec2(5, 5)
    units = [yusuf(1, health=300), yusuf(2, dead=True)]
    rects = hud.unit_bars(camera, units, 1, DATA, 1280, 720)
    assert len(rects) == 3  # background, health, mana
    background, health, _ = rects
    assert health.w == hud.BAR_W / 2  # half health
    assert abs(background.x + background.w / 2 - 640) < 1  # centred above the unit


def test_ability_slots_show_cooldown_and_cost() -> None:
    spit = DATA.ability_ids.index("yusuf_fire_spit")
    rain = DATA.ability_ids.index("yusuf_ember_rain")
    me = SelfState((AbilityState(spit, 2.5, 5.0), AbilityState(rain, 0.0, 40.0)))
    rects = hud.ability_bar(me, yusuf(1, mana=50), DATA, 1280, 720)
    # Slot 1: background, face, cooldown shade (half). Slot 2: background, face (no shade).
    assert len(rects) == 5
    assert rects[2].h == hud.SLOT_SIZE / 2
    assert rects[1].color != rects[4].color  # Ember Rain costs 100 mana: shown as unaffordable


def test_death_overlay_only_while_dead() -> None:
    assert hud.death_overlay(SelfState(), 800, 600, 5.0) == []
    assert hud.death_overlay(SelfState((), 2.5), 800, 600, 5.0)


def test_warning_grows_as_the_hit_approaches() -> None:
    event = EventState(1, 10, EventKind.WARNING, 0, Vec2(3, 3), 2.0, 0, 6.28, 1.0)
    early = hud.event_decals([(event, 0.25)])
    late = hud.event_decals([(event, 0.75)])
    assert early[1].radius < late[1].radius
