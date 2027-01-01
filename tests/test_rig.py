"""The jointed box rigs: their skeletons hold together, and joints turn what hangs off them."""

import pytest
from pyglm import glm

from moba_client.render.rig import (
    HUMANOID_RIG,
    PROTOTYPES,
    RIG_MODELS,
    YUSUF_RIG,
    Bone,
    Box,
    Rig,
    RigPose,
    bone_matrices,
    lowest_point,
    pose_rig,
)
from moba_client.render.rig_animation import RIG_CLIPS


@pytest.mark.parametrize("rig", (*PROTOTYPES, *RIG_MODELS.values()), ids=lambda r: r.name)
def test_rigs_stand_on_the_ground(rig: Rig) -> None:
    assert lowest_point(rig) == pytest.approx(0.0, abs=0.02)


@pytest.mark.parametrize("rig", (*PROTOTYPES, *RIG_MODELS.values()), ids=lambda r: r.name)
def test_every_limb_has_two_bones(rig: Rig) -> None:
    parents = {b.name: b.parent for b in rig.bones}
    lower = [name for name in parents if name.startswith(("shin", "forearm", "foreleg"))]
    assert len(lower) == 4
    for name in lower:
        upper = parents[name]
        assert upper is not None and parents[upper] is not None  # on a limb bone, on the body


def _joint(rig: Rig, pose: RigPose, bone: str) -> glm.vec3:
    m = bone_matrices(rig, pose, glm.mat4(1.0))[bone]
    return glm.vec3(m * glm.vec4(0.0, 0.0, 0.0, 1.0))


def test_bending_the_knee_moves_the_foot_but_not_the_knee() -> None:
    rest = RigPose()
    bent = RigPose({"shin_l": (-1.2, 0.0, 0.0)})
    knee = _joint(HUMANOID_RIG, rest, "shin_l")
    assert _joint(HUMANOID_RIG, bent, "shin_l") == knee
    boot = max(i for i, b in enumerate(HUMANOID_RIG.boxes) if b.bone == "shin_l")
    m = pose_rig(HUMANOID_RIG, bent, 0, 0, 0)[boot]
    back = glm.vec3(m * glm.vec4(0, 0, 0, 1))
    assert back.y > knee.y - 0.2


def test_a_turned_parent_carries_its_children() -> None:
    raised = RigPose({"upper_arm_r": (1.5, 0.0, 0.0)})
    hand_rest = _joint(HUMANOID_RIG, RigPose(), "forearm_r")
    hand_up = _joint(HUMANOID_RIG, raised, "forearm_r")
    assert hand_up.y > hand_rest.y + 0.15
    assert hand_up.x > hand_rest.x + 0.15


def test_yusuf_opens_his_jaw() -> None:
    jaw = next(i for i, b in enumerate(YUSUF_RIG.boxes) if b.bone == "jaw")
    shut = pose_rig(YUSUF_RIG, RigPose(), 0, 0, 0)[jaw]
    open_ = pose_rig(YUSUF_RIG, RigPose({"jaw": (-0.6, 0.0, 0.0)}), 0, 0, 0)[jaw]
    assert (open_ * glm.vec4(0, 0, 0, 1)).y < (shut * glm.vec4(0, 0, 0, 1)).y


@pytest.mark.parametrize("rig", (*PROTOTYPES, *RIG_MODELS.values()), ids=lambda r: r.name)
@pytest.mark.parametrize("clip", RIG_CLIPS, ids=lambda c: c.name)
def test_clips_only_turn_bones_the_rig_has(rig: Rig, clip: object) -> None:
    names = {b.name for b in rig.bones}
    for t in (0.0, 0.3, 0.9):
        assert set(clip.play(rig, t).turns) <= names  # type: ignore[attr-defined]


def test_a_bone_before_its_parent_is_refused() -> None:
    with pytest.raises(ValueError, match="before its parent"):
        Rig("bad", (Bone("child", "root", (0, 0, 0)), Bone("root", None, (0, 0, 0))), ())
    with pytest.raises(ValueError, match="unknown bone"):
        Rig("bad", (Bone("root", None, (0, 0, 0)),), (Box("nope", (1, 1, 1), (0, 0, 0), "dark"),))
