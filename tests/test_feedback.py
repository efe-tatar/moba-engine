"""Hit feedback and battlefield readability: flashes, numbers, health trails, warnings."""

import dataclasses
from pathlib import Path

from moba_client import hud
from moba_client.feedback import FLASH_TIME, NUMBER_TIME, TRAIL_HOLD, Feedback
from moba_client.interpolation import UnitView
from moba_client.render.hero_model import MODELS
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.protocol import UNIT_SLOWED, UNIT_STUNNED

DATA = load_game_data(Path(__file__).parent.parent / "data")
TURRET = DATA.unit_kinds.index("turret") + 1


def unit(health: int, dead: bool = False, unit_id: int = 1) -> UnitView:
    return UnitView(unit_id, 0, Vec2(0, 0), 0.0, health=health, max_health=600, dead=dead)


def test_a_hit_flashes_and_shows_its_damage() -> None:
    fb = Feedback()
    fb.update([unit(600)], 0.0, 0.016)
    fb.update([unit(450)], 0.1, 0.016)
    assert [(n.amount, n.heal) for n in fb.numbers] == [(150, False)]
    assert fb.flash(1, 0.1) == 1.0
    assert 0 < fb.flash(1, 0.1 + FLASH_TIME / 2) < 1
    assert fb.flashes(0.1 + FLASH_TIME) == {}


def test_a_hit_spread_over_frames_is_one_number() -> None:
    fb = Feedback()
    for i, health in enumerate((600, 560, 500, 480)):
        fb.update([unit(health)], i * 0.03, 0.03)
    assert [n.amount for n in fb.numbers] == [120]
    fb.update([unit(400)], 1.0, 0.03)  # much later: a new number
    assert [n.amount for n in fb.numbers] == [80]  # (the old one has floated away)


def test_numbers_fade_out_and_follow_their_unit() -> None:
    fb = Feedback()
    fb.update([unit(600)], 0.0, 0.016)
    fb.update([unit(500)], 0.1, 0.016)
    fb.update([unit(500)], 0.1 + NUMBER_TIME, 0.016)
    assert fb.numbers == []
    fb.update([unit(400)], 2.0, 0.016)
    fb.update([], 2.1, 0.016)  # the unit is gone (out of sight)
    assert fb.numbers == []


def test_burn_ticks_pool_instead_of_spraying_numbers() -> None:
    fb = Feedback()
    fb.update([unit(600)], 0.0, 0.016)
    for i, health in enumerate((597, 594, 591)):
        fb.update([unit(health)], 0.5 * (i + 1), 0.016)
    assert fb.numbers == []
    assert fb.flashes(1.5) == {}
    fb.update([unit(588)], 2.0, 0.016)
    assert [n.amount for n in fb.numbers] == [12]


def test_heals_show_but_regeneration_and_respawns_do_not() -> None:
    fb = Feedback()
    fb.update([unit(300)], 0.0, 0.016)
    fb.update([unit(303)], 0.1, 0.016)  # regeneration
    assert fb.numbers == []
    fb.update([unit(400)], 0.2, 0.016)
    assert [(n.amount, n.heal) for n in fb.numbers] == [(97, True)]
    fb = Feedback()
    fb.update([unit(0, dead=True)], 0.0, 0.016)
    fb.update([unit(600)], 0.1, 0.016)
    assert fb.numbers == []


def test_the_lost_chunk_waits_then_drains() -> None:
    fb = Feedback()
    fb.update([unit(600)], 0.0, 0.016)
    fb.update([unit(300)], 0.1, 0.016)
    assert fb.trail[1] == 600
    fb.update([unit(300)], 0.1 + TRAIL_HOLD / 2, 0.016)
    assert fb.trail[1] == 600  # still holding
    now = 0.1 + TRAIL_HOLD
    for _ in range(60):
        now += 0.016
        fb.update([unit(300)], now, 0.016)
    assert fb.trail[1] == 300
    fb.update([unit(500)], now + 0.1, 0.016)
    assert fb.trail[1] == 500  # healing pulls it up at once


def test_status_labels() -> None:
    assert hud._status_label(UNIT_STUNNED | UNIT_SLOWED)[0] == "Stunned"  # pyright: ignore
    assert hud._status_label(UNIT_SLOWED)[0] == "Slowed"  # pyright: ignore
    assert hud._status_label(0) is None  # pyright: ignore[reportPrivateUsage]


def test_enemy_turret_range_shows_when_close() -> None:
    me = UnitView(1, 0, Vec2(0, 0), 0.0, health=600, max_health=600)
    reach = DATA.structures["turret"].attack.range  # pyright: ignore[reportOptionalMemberAccess]
    turret = UnitView(9, 1, Vec2(reach + 10, 0), 0.0, TURRET, health=2400, max_health=2400)
    assert hud.turret_ranges([me, turret], me, DATA) == []
    near = dataclasses.replace(turret, pos=Vec2(reach + 1, 0))
    (ring,) = hud.turret_ranges([me, near], me, DATA)
    inside = dataclasses.replace(turret, pos=Vec2(reach - 1, 0))
    ring_inside, fill = hud.turret_ranges([me, inside], me, DATA)
    assert ring.radius == reach and ring.alpha < ring_inside.alpha and fill.fill == 1.0
    own = dataclasses.replace(inside, team=0)
    assert hud.turret_ranges([me, own], me, DATA) == []


def test_heroes_wear_their_own_colours() -> None:
    for hero in ("yusuf", "hooker"):
        assert not [p for p in MODELS[hero] if p.color.startswith("team")], hero
