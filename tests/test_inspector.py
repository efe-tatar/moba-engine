"""The model inspector and the animations it plays (no GPU needed)."""

import math
from pathlib import Path

import pytest
from pyglm import glm

from moba_client.inspector import InspectorModel, OrbitCamera, build_subjects, stage
from moba_client.render.animation import (
    CLIPS,
    DEATH_SHOWN,
    AnimState,
    UnitAnimator,
    clip,
    frame_at,
    is_arm,
    is_leg,
)
from moba_client.render.hero_model import (
    BRUTE,
    DRAKE,
    MODELS,
    SORCERESS,
    Part,
    pose,
    pose_frame,
)
from moba_client.render.hero_model import walk_frame as walk_swing
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.protocol import pack_action, unpack_action
from moba_shared.units import Action

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)


def test_every_hero_structure_dummy_prop_projectile_and_map_is_listed() -> None:
    subjects = build_subjects(DATA, DATA_DIR)
    categories = {s.category for s in subjects}
    assert categories == {
        "Heroes",
        "Rigs",
        "Old models",
        "Structures",
        "Dummies",
        "Minions",
        "Props",
        "Projectiles",
        "Maps",
    }
    names = {s.name for s in subjects}
    assert {"Yusuf", "Hooker", "Zalim Büşra", "Turret", "Turret (wreck)"} <= names
    assert {"Training Dummy", "Sky Bridge", "Shipyard", "Ruins", "Training", "Mast"} <= names
    animated = ("Heroes", "Rigs", "Old models", "Dummies", "Minions")
    assert all(s.animated == (s.category in animated) for s in subjects)
    assert "Knight" in names


def test_browsing_wraps_around_and_jumps_between_categories() -> None:
    model = InspectorModel(build_subjects(DATA, DATA_DIR))
    model.step_subject(-1)
    assert model.subject.category == "Maps"  # the last subject
    model.step_category(1)
    assert model.subject.category == "Heroes" and model.index == 0
    model.step_category(1)
    assert model.subject.category == "Rigs"
    model.step_category(1)
    assert model.subject.category == "Old models"
    model.step_category(1)
    assert model.subject.category == "Structures"
    assert model.find("shipyard") and model.subject.name == "Shipyard"
    assert not model.find("nothing like this")


def test_animations_play_and_pause() -> None:
    model = InspectorModel(build_subjects(DATA, DATA_DIR))
    model.pick_clip(2)
    assert model.clip.name == "attack" and model.time == 0.0
    model.update(0.5)
    assert model.time == pytest.approx(0.5)
    model.step_frame(1)  # stepping pauses
    assert not model.playing
    model.update(1.0)
    assert model.time == pytest.approx(0.5 + 1 / 30)
    model.step_speed(10)
    assert model.speed == 2.0
    assert model.frame() is not None
    model.find("maps")
    assert model.frame() is None  # nothing to animate on a map


def test_orbit_camera_keeps_its_distance_and_stays_above_the_ground() -> None:
    camera = OrbitCamera()
    camera.focus = glm.vec3(4.0, 1.0, 4.0)
    camera.distance = 5.0
    camera.orbit(1000, -5000)
    assert glm.distance(camera.eye(), camera.focus) == pytest.approx(5.0)
    assert camera.pitch >= -0.2
    camera.drag(100, 0, 720)
    assert camera.focus.y == pytest.approx(1.0, abs=1e-5)  # a sideways drag stays level


def test_stage_is_a_small_island_with_the_prop_in_the_middle() -> None:
    m = stage("L")
    assert m.look.prop(4, 4) == "L"
    assert m.grid.is_walkable(4, 4) and not m.grid.is_walkable(0, 0)


def test_walk_frames_pose_exactly_like_the_game_walk() -> None:
    for swing in (-1.0, 0.0, 0.4):
        old = pose(BRUTE, 2.0, 3.0, 0.5, swing, 1.0)
        new = pose_frame(BRUTE, 2.0, 3.0, 0.5, walk_swing(BRUTE, swing), 1.0)
        assert all(a == b for a, b in zip(old, new, strict=True))


def test_arms_and_legs_are_told_apart() -> None:
    arms = [p for p in BRUTE if is_arm(p)]
    assert sum(p.color not in ("iron", "chain") for p in arms) == 8  # and the anchor held
    assert sum(is_leg(p) for p in BRUTE) == 6  # two legs: leg, foot and claws
    assert not any(is_arm(p) for p in DRAKE)  # four legs, no arms


@pytest.mark.parametrize("parts", [*MODELS.values()], ids=[*MODELS])
def test_every_clip_gives_sane_frames_for_every_model(parts: tuple[Part, ...]) -> None:
    for c in CLIPS:
        for i in range(40):
            f = frame_at(c, parts, i * 0.05)
            values = (*f.limbs, f.lift, f.forward, f.pitch, f.roll)
            assert all(math.isfinite(v) and abs(v) < 4 for v in values), c.name


def test_one_shot_clips_start_and_end_at_rest() -> None:
    for name in ("attack", "cast"):
        c = clip(name)
        for parts in (SORCERESS, DRAKE):
            for t in (0.0, c.duration):
                f = c.play(parts, t)
                assert all(abs(a) < 1e-6 for a in f.limbs), name
                assert abs(f.pitch) < 1e-6 and abs(f.forward) < 1e-6, name


def test_casting_raises_the_arms_and_death_lies_down() -> None:
    cast = clip("cast").play(SORCERESS, 0.4)
    arms = [a for p, a in zip(SORCERESS, cast.limbs, strict=True) if is_arm(p)]
    assert arms and all(a > 2 for a in arms)
    dead = clip("death").play(BRUTE, clip("death").duration)
    assert dead.roll == pytest.approx(math.pi / 2)


# --- in the game ------------------------------------------------------------------------

ALIVE = AnimState(dead=False, stunned=False, action=0)


def test_a_new_action_plays_its_clip_but_one_seen_first_does_not() -> None:
    anim = UnitAnimator()
    first = AnimState(False, False, pack_action(Action.ATTACK, 5))
    anim.frame(1, BRUTE, first, 0.0, 0.0)  # joined mid-game: that attack is old news
    rest = anim.frame(1, BRUTE, first, 0.0, 0.3)
    attacking = anim.frame(
        1, BRUTE, AnimState(False, False, pack_action(Action.ATTACK, 6)), 0.0, 1.0
    )
    swung = anim.frame(1, BRUTE, AnimState(False, False, pack_action(Action.ATTACK, 6)), 0.0, 1.3)
    assert rest is not None and swung is not None and attacking is not None
    hook_arm = next(i for i, p in enumerate(BRUTE) if is_arm(p) and p.center[2] > 0)
    assert abs(rest.limbs[hook_arm]) < 0.1
    assert swung.limbs[hook_arm] > 1.0  # striking 0.3 s in
    done = anim.frame(1, BRUTE, AnimState(False, False, pack_action(Action.ATTACK, 6)), 0.0, 2.0)
    assert done is not None and abs(done.limbs[hook_arm]) < 0.1


def test_legs_keep_walking_under_an_attack() -> None:
    anim = UnitAnimator()
    anim.frame(1, BRUTE, ALIVE, 1.0, 0.0)
    f = anim.frame(1, BRUTE, AnimState(False, False, pack_action(Action.ATTACK, 1)), 1.0, 0.3)
    assert f is not None
    legs = [a for p, a in zip(BRUTE, f.limbs, strict=True) if is_leg(p)]
    assert legs and all(abs(a) > 0.3 for a in legs)


def test_dead_heroes_fall_then_disappear_and_stunned_ones_sway() -> None:
    anim = UnitAnimator()
    dead = AnimState(True, False, 0)
    assert anim.frame(1, SORCERESS, dead, 0.0, 10.0) is not None
    lying = anim.frame(1, SORCERESS, dead, 0.0, 11.0)
    assert lying is not None and lying.roll == pytest.approx(math.pi / 2)
    assert anim.frame(1, SORCERESS, dead, 0.0, 10.0 + DEATH_SHOWN) is None
    assert anim.frame(1, SORCERESS, ALIVE, 0.0, 20.0) is not None  # respawned
    stunned = AnimState(False, True, 0)
    anim.frame(2, BRUTE, stunned, 0.0, 0.2)  # the stun starts
    swaying = anim.frame(2, BRUTE, stunned, 0.0, 0.5)
    assert swaying is not None and swaying.roll != 0


def test_actions_pack_into_one_byte_and_wrap() -> None:
    assert unpack_action(pack_action(Action.CAST, 3)) == (Action.CAST, 3)
    assert unpack_action(pack_action(Action.ATTACK, 64 + 2)) == (Action.ATTACK, 2)
    assert 0 <= pack_action(Action.CAST, 10_000) <= 0xFF


def test_rigs_play_their_own_clips() -> None:
    model = InspectorModel(build_subjects(DATA, DATA_DIR))
    assert model.find("yusuf") and model.subject.rig is not None
    names = [c.name for c in model.clips]
    assert names == ["rest", "idle", "walk", "attack", "cast", "stunned", "death", "bend"]
    model.pick_clip(2)
    model.update(0.3)
    posed = model.posed(Vec2(4.5, 4.5), 0.0)
    assert posed is not None
    parts, matrices = posed
    assert len(parts) == len(matrices) == len(model.subject.rig.boxes)
    assert model.frame() is None  # rigs are not played with the box models' frames


def test_old_box_models_are_kept() -> None:
    model = InspectorModel(build_subjects(DATA, DATA_DIR))
    old = [s for s in model.subjects if s.category == "Old models"]
    assert {s.kind for s in old} == set(DATA.hero_ids)
    assert all(s.rig is None and s.old for s in old)
