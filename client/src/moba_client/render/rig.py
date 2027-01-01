"""Jointed box models: a skeleton of bones, with boxes fixed to the bones.

The successor of hero_model.py's one-pivot parts (kept there as the old models): every limb
has two bones (a thigh and a shin, an upper arm and a forearm), so knees and elbows bend,
and the torso, neck and tail are chains of bones that bend along their length. Animations
are in rig_animation.py.

Axes are the same as in hero_model.py: a model faces +x, +y is up, +z is its right side.
A joint turns its bone by (pitch, roll, yaw):
    pitch  about z (side axis): + swings the bone's far end forward and up
    roll   about x (forward axis): + tips +z side down, i.e. swings a right arm inwards
    yaw    about y (up axis): + turns the bone to the left (towards -z)
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from pyglm import glm

from moba_client.render.hero_model import Part

type Angles = tuple[float, float, float]
"""(pitch, roll, yaw) in radians."""
type Vec3 = tuple[float, float, float]

NO_TURN: Angles = (0.0, 0.0, 0.0)


@dataclass(frozen=True, slots=True)
class Bone:
    name: str
    parent: str | None
    joint: Vec3
    """Where the joint sits, in the parent bone's space (in model space for the root)."""
    rest: Angles = NO_TURN
    """How the bone is turned when nothing animates it."""


@dataclass(frozen=True, slots=True)
class Box:
    bone: str
    size: Vec3
    """Along the bone's own (forward, up, side) axes."""
    center: Vec3
    """In the bone's space: (0, -0.1, 0) hangs a box 0.1 below its joint."""
    color: str
    """A colour role, as in hero_model.Part."""
    texture: str = ""
    front: str = ""
    tilt: Angles = NO_TURN
    """The box turned about its own centre, for things set at an angle on a bone."""


@dataclass(frozen=True, slots=True)
class Rig:
    name: str
    bones: tuple[Bone, ...]
    """Parents come before their children."""
    boxes: tuple[Box, ...]
    parts: tuple[Part, ...] = field(init=False)
    """The boxes as hero_model parts, for the renderer's colours and skins."""

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for bone in self.bones:
            if bone.parent is not None and bone.parent not in seen:
                raise ValueError(f"{self.name}: bone {bone.name!r} comes before its parent")
            seen.add(bone.name)
        for box in self.boxes:
            if box.bone not in seen:
                raise ValueError(f"{self.name}: a box is on unknown bone {box.bone!r}")
        parts = tuple(
            Part(b.size, b.center, 0.0, 0.0, b.color, b.texture, b.front) for b in self.boxes
        )
        object.__setattr__(self, "parts", parts)


@dataclass(frozen=True, slots=True)
class RigPose:
    """One moment of a rig animation: joint turns on top of the rest pose, and the whole
    model moved."""

    turns: Mapping[str, Angles] = field(default_factory=dict[str, Angles])
    lift: float = 0.0
    forward: float = 0.0
    pitch: float = 0.0
    """The whole model tilted about its feet, + lifts the front."""
    roll: float = 0.0
    """The whole model tipped over sideways about its feet, + towards its left."""


def _turn(m: glm.mat4, a: Angles) -> glm.mat4:
    pitch, roll, yaw = a
    if yaw:
        m = glm.rotate(m, yaw, glm.vec3(0.0, 1.0, 0.0))
    if roll:
        m = glm.rotate(m, roll, glm.vec3(1.0, 0.0, 0.0))
    if pitch:
        m = glm.rotate(m, pitch, glm.vec3(0.0, 0.0, 1.0))
    return m


def bone_matrices(rig: Rig, pose: RigPose, base: glm.mat4) -> dict[str, glm.mat4]:
    """Every bone's space, as a matrix from bone space to world space."""
    out: dict[str, glm.mat4] = {}
    for bone in rig.bones:
        parent = base if bone.parent is None else out[bone.parent]
        m = glm.translate(parent, glm.vec3(*bone.joint))
        rest, extra = bone.rest, pose.turns.get(bone.name, NO_TURN)
        m = _turn(m, (rest[0] + extra[0], rest[1] + extra[1], rest[2] + extra[2]))
        out[bone.name] = m
    return out


def pose_rig(
    rig: Rig, pose: RigPose, x: float, z: float, facing: float, y: float = 0.0
) -> list[glm.mat4]:
    """Model matrix of every box (for a unit cube centred on the origin), in rig.parts order.

    facing: radians on the ground plane (0 = +x, towards +z); y: the ground's height.
    """
    base = glm.translate(glm.vec3(x, y + pose.lift, z))
    base = glm.rotate(base, -facing, glm.vec3(0.0, 1.0, 0.0))
    if pose.forward:
        base = glm.translate(base, glm.vec3(pose.forward, 0.0, 0.0))
    if pose.roll:
        base = glm.rotate(base, pose.roll, glm.vec3(1.0, 0.0, 0.0))
    if pose.pitch:
        base = glm.rotate(base, pose.pitch, glm.vec3(0.0, 0.0, 1.0))
    bones = bone_matrices(rig, pose, base)
    matrices: list[glm.mat4] = []
    for box in rig.boxes:
        m = glm.translate(bones[box.bone], glm.vec3(*box.center))
        m = _turn(m, box.tilt)
        matrices.append(glm.scale(m, glm.vec3(*box.size)))
    return matrices


def _corners(rig: Rig, pose: RigPose) -> list[glm.vec3]:
    out: list[glm.vec3] = []
    for m in pose_rig(rig, pose, 0.0, 0.0, 0.0):
        for cx in (-0.5, 0.5):
            for cy in (-0.5, 0.5):
                for cz in (-0.5, 0.5):
                    out.append(glm.vec3(m * glm.vec4(cx, cy, cz, 1.0)))
    return out


def lowest_point(rig: Rig, pose: RigPose | None = None) -> float:
    """Height of the lowest box corner in this pose (the rest pose by default)."""
    return min(c.y for c in _corners(rig, pose or RigPose()))


def highest_point(rig: Rig) -> float:
    return max(c.y for c in _corners(rig, RigPose()))


def front_point(rig: Rig) -> float:
    """How far the model reaches forward at rest."""
    return max(c.x for c in _corners(rig, RigPose()))


# --- A humanoid -----------------------------------------------------------------------------


def _humanoid() -> Rig:
    bones = [
        Bone("pelvis", None, (0.0, 0.56, 0.0)),
        Bone("spine", "pelvis", (0.0, 0.07, 0.0)),
        Bone("chest", "spine", (0.0, 0.15, 0.0)),
        Bone("neck", "chest", (0.0, 0.22, 0.0)),
        Bone("head", "neck", (0.0, 0.07, 0.0)),
    ]
    boxes = [
        Box("pelvis", (0.20, 0.15, 0.30), (0.0, 0.0, 0.0), "dark", "cloth"),
        Box("pelvis", (0.22, 0.05, 0.32), (0.0, 0.065, 0.0), "belt", "leather"),
        Box("pelvis", (0.05, 0.05, 0.06), (0.115, 0.065, 0.0), "gold"),  # buckle
        Box("spine", (0.18, 0.16, 0.27), (0.0, 0.075, 0.0), "team_dark", "cloth"),
        Box("chest", (0.22, 0.23, 0.36), (0.0, 0.11, 0.0), "team", "cloth"),
        Box("chest", (0.24, 0.05, 0.38), (0.0, 0.2, 0.0), "team_dark", "trim"),  # collar
        Box("neck", (0.09, 0.09, 0.09), (0.0, 0.04, 0.0), "light"),
        Box("head", (0.26, 0.26, 0.25), (0.01, 0.13, 0.0), "light"),
        Box("head", (0.28, 0.07, 0.27), (-0.01, 0.27, 0.0), "hair", "hair"),
        Box("head", (0.07, 0.19, 0.27), (-0.115, 0.17, 0.0), "hair", "hair"),
        Box("head", (0.02, 0.05, 0.05), (0.145, 0.15, -0.06), "eyes"),
        Box("head", (0.02, 0.05, 0.05), (0.145, 0.15, 0.06), "eyes"),
        Box("head", (0.04, 0.04, 0.05), (0.15, 0.095, 0.0), "light"),  # nose
    ]
    for s, side in ((-1, "l"), (1, "r")):
        bones += [
            Bone(f"upper_arm_{side}", "chest", (0.0, 0.19, 0.235 * s), (0.0, -0.1 * s, 0.0)),
            Bone(f"forearm_{side}", f"upper_arm_{side}", (0.0, -0.23, 0.0), (0.15, 0.0, 0.0)),
            Bone(f"thigh_{side}", "pelvis", (0.0, -0.04, 0.09 * s)),
            Bone(f"shin_{side}", f"thigh_{side}", (0.0, -0.26, 0.0)),
        ]
        boxes += [
            Box(f"upper_arm_{side}", (0.12, 0.13, 0.13), (0.0, -0.03, 0.0), "team", "cloth"),
            Box(f"upper_arm_{side}", (0.10, 0.22, 0.10), (0.0, -0.12, 0.0), "team_dark", "cloth"),
            Box(f"forearm_{side}", (0.09, 0.20, 0.09), (0.0, -0.1, 0.0), "light"),
            Box(f"forearm_{side}", (0.11, 0.07, 0.11), (0.0, -0.05, 0.0), "boots", "leather"),
            Box(f"forearm_{side}", (0.10, 0.09, 0.09), (0.01, -0.24, 0.0), "light"),  # hand
            Box(f"thigh_{side}", (0.14, 0.27, 0.13), (0.0, -0.13, 0.0), "dark", "cloth"),
            Box(f"shin_{side}", (0.12, 0.22, 0.12), (0.0, -0.11, 0.0), "boots", "leather"),
            Box(f"shin_{side}", (0.21, 0.07, 0.13), (0.045, -0.225, 0.0), "boots", "leather"),
        ]
    return Rig("Humanoid", tuple(bones), tuple(boxes))


# --- The Dragon prototype: Yusuf's rig before he became Yusuf -----------------------------


def _dragon() -> Rig:
    bones = [
        Bone("hips", None, (-0.2, 0.49, 0.0)),
        Bone("belly", "hips", (0.13, 0.01, 0.0)),
        Bone("chest", "belly", (0.22, 0.02, 0.0)),
        Bone("neck_1", "chest", (0.18, 0.08, 0.0), (0.8, 0.0, 0.0)),
        Bone("neck_2", "neck_1", (0.15, 0.0, 0.0), (-0.25, 0.0, 0.0)),
        Bone("head", "neck_2", (0.14, 0.0, 0.0), (-0.55, 0.0, 0.0)),
        Bone("jaw", "head", (0.03, -0.045, 0.0)),
        Bone("tail_1", "hips", (-0.13, 0.03, 0.0), (0.12, 0.0, 0.0)),
        Bone("tail_2", "tail_1", (-0.22, 0.0, 0.0), (-0.15, 0.0, 0.0)),
        Bone("tail_3", "tail_2", (-0.21, 0.0, 0.0), (-0.25, 0.0, 0.0)),
    ]
    boxes = [
        Box("hips", (0.26, 0.24, 0.30), (-0.02, 0.0, 0.0), "drake", "scales"),
        Box("belly", (0.24, 0.26, 0.32), (0.11, 0.0, 0.0), "drake", "scales"),
        Box("belly", (0.34, 0.05, 0.24), (0.08, -0.13, 0.0), "belly", "belly"),
        Box("chest", (0.24, 0.30, 0.34), (0.11, 0.01, 0.0), "drake", "scales"),
        Box("chest", (0.20, 0.05, 0.26), (0.1, -0.15, 0.0), "belly", "belly"),
        Box("neck_1", (0.17, 0.16, 0.17), (0.08, 0.0, 0.0), "drake", "scales"),
        Box("neck_1", (0.15, 0.04, 0.12), (0.07, -0.08, 0.0), "belly", "belly"),
        Box("neck_2", (0.16, 0.14, 0.15), (0.075, 0.0, 0.0), "drake", "scales"),
        Box("head", (0.24, 0.17, 0.22), (0.09, 0.035, 0.0), "drake", "scales"),
        Box("head", (0.16, 0.08, 0.16), (0.27, 0.01, 0.0), "drake", "snout"),  # snout
        Box("head", (0.03, 0.04, 0.045), (0.205, 0.09, -0.08), "gold"),
        Box("head", (0.03, 0.04, 0.045), (0.205, 0.09, 0.08), "gold"),
        Box("jaw", (0.30, 0.05, 0.15), (0.17, -0.02, 0.0), "drake_dark", "scales"),
        Box("jaw", (0.22, 0.02, 0.11), (0.19, 0.01, 0.0), "mouth"),
        Box("tail_1", (0.23, 0.16, 0.16), (-0.11, 0.0, 0.0), "drake", "scales"),
        Box("tail_2", (0.22, 0.12, 0.12), (-0.11, 0.0, 0.0), "drake", "scales"),
        Box("tail_3", (0.22, 0.08, 0.08), (-0.11, 0.0, 0.0), "drake", "scales"),
        Box("tail_3", (0.12, 0.11, 0.03), (-0.25, 0.0, 0.0), "wing", "membrane"),  # spade
    ]
    for s, side in ((-1, "l"), (1, "r")):
        bones += [
            # Horns and wings ride on the head and chest without bones of their own.
            Bone(f"upper_leg_{side}", "chest", (0.07, -0.08, 0.15 * s), (-0.2, 0.0, 0.0)),
            Bone(f"foreleg_{side}", f"upper_leg_{side}", (0.0, -0.2, 0.0), (0.35, 0.0, 0.0)),
            Bone(f"thigh_{side}", "hips", (-0.02, -0.05, 0.15 * s), (0.45, 0.0, 0.0)),
            Bone(f"shin_{side}", f"thigh_{side}", (0.0, -0.22, 0.0), (-0.95, 0.0, 0.0)),
            Bone(f"wing_arm_{side}", "chest", (0.02, 0.14, 0.12 * s), (0.0, -0.55 * s, -0.6 * s)),
            Bone(
                f"wing_hand_{side}",
                f"wing_arm_{side}",
                (0.0, 0.0, 0.26 * s),
                (0.0, 0.2 * s, -0.9 * s),
            ),
        ]
        boxes += [
            Box(
                "head",
                (0.15, 0.05, 0.05),
                (-0.03, 0.13, 0.08 * s),
                "horn",
                "horn",
                tilt=(-0.6, 0, 0),
            ),
            Box(f"upper_leg_{side}", (0.12, 0.21, 0.12), (0.0, -0.09, 0.0), "drake", "scales"),
            Box(f"foreleg_{side}", (0.10, 0.20, 0.10), (0.0, -0.1, 0.0), "drake", "scales"),
            Box(
                f"foreleg_{side}",
                (0.15, 0.06, 0.12),
                (0.03, -0.205, 0.0),
                "drake_dark",
                "scales",
                tilt=(-0.15, 0.0, 0.0),
            ),
            Box(f"thigh_{side}", (0.17, 0.24, 0.14), (0.0, -0.1, 0.0), "drake", "scales"),
            Box(f"shin_{side}", (0.10, 0.22, 0.10), (0.0, -0.11, 0.0), "drake", "scales"),
            Box(
                f"shin_{side}",
                (0.16, 0.06, 0.12),
                (0.03, -0.225, 0.0),
                "drake_dark",
                "scales",
                tilt=(0.5, 0.0, 0.0),
            ),
            Box(
                f"wing_arm_{side}", (0.06, 0.05, 0.27), (0.0, 0.0, 0.13 * s), "drake_dark", "scales"
            ),
            Box(f"wing_arm_{side}", (0.26, 0.02, 0.24), (-0.13, 0.0, 0.13 * s), "wing", "membrane"),
            Box(
                f"wing_hand_{side}",
                (0.05, 0.04, 0.28),
                (0.0, 0.0, 0.14 * s),
                "drake_dark",
                "scales",
            ),
            Box(
                f"wing_hand_{side}", (0.30, 0.02, 0.26), (-0.15, 0.0, 0.13 * s), "wing", "membrane"
            ),
        ]
    return Rig("Dragon", tuple(bones), tuple(boxes))


# --- Yusuf, the red fire drake pup --------------------------------------------------------


def _yusuf_side(s: int, side: str) -> tuple[list[Bone], list[Box]]:
    """One side of Yusuf (s -1 = left, 1 = right): two legs, a wing, a horn and a fin."""
    bones = [
        Bone(f"upper_leg_{side}", "chest", (0.07, -0.08, 0.15 * s), (-0.2, 0.0, 0.0)),
        Bone(f"foreleg_{side}", f"upper_leg_{side}", (0.0, -0.2, 0.0), (0.35, 0.0, 0.0)),
        Bone(f"thigh_{side}", "hips", (-0.02, -0.05, 0.15 * s), (0.45, 0.0, 0.0)),
        Bone(f"shin_{side}", f"thigh_{side}", (0.0, -0.22, 0.0), (-0.95, 0.0, 0.0)),
        Bone(f"wing_arm_{side}", "chest", (0.02, 0.15, 0.12 * s), (0.0, -0.55 * s, -0.6 * s)),
        Bone(
            f"wing_hand_{side}", f"wing_arm_{side}", (0.0, 0.0, 0.26 * s), (0.0, 0.2 * s, -0.9 * s)
        ),
    ]
    boxes = [
        # Legs: scaly, a thick haunch at the back, dark feet with pale claws.
        Box(f"upper_leg_{side}", (0.12, 0.21, 0.12), (0.0, -0.09, 0.0), "drake", "scales"),
        Box(f"foreleg_{side}", (0.10, 0.20, 0.10), (0.0, -0.1, 0.0), "drake", "scales"),
        Box(
            f"foreleg_{side}",
            (0.15, 0.06, 0.12),
            (0.03, -0.205, 0.0),
            "drake_dark",
            "scales",
            tilt=(-0.15, 0.0, 0.0),
        ),
        Box(
            f"foreleg_{side}",
            (0.03, 0.035, 0.11),
            (0.115, -0.22, 0.0),
            "horn",
            tilt=(-0.15, 0.0, 0.0),
        ),
        Box(f"thigh_{side}", (0.18, 0.25, 0.15), (0.0, -0.1, 0.0), "drake", "scales"),
        Box(f"shin_{side}", (0.10, 0.22, 0.10), (0.0, -0.11, 0.0), "drake", "scales"),
        Box(
            f"shin_{side}",
            (0.16, 0.06, 0.12),
            (0.03, -0.225, 0.0),
            "drake_dark",
            "scales",
            tilt=(0.5, 0.0, 0.0),
        ),
        Box(f"shin_{side}", (0.03, 0.035, 0.11), (0.11, -0.19, 0.0), "horn", tilt=(0.5, 0.0, 0.0)),
        # Wings: a scaly arm along the top edge, gold membrane behind it, a claw at the tip.
        Box(f"wing_arm_{side}", (0.07, 0.06, 0.27), (0.0, 0.0, 0.13 * s), "drake", "scales"),
        Box(f"wing_arm_{side}", (0.26, 0.02, 0.24), (-0.13, 0.0, 0.13 * s), "wing", "membrane"),
        Box(f"wing_hand_{side}", (0.05, 0.05, 0.28), (0.0, 0.0, 0.14 * s), "drake", "scales"),
        Box(f"wing_hand_{side}", (0.30, 0.02, 0.26), (-0.15, 0.0, 0.13 * s), "wing", "membrane"),
        Box(f"wing_hand_{side}", (0.04, 0.07, 0.04), (0.0, 0.04, 0.29 * s), "horn"),
        # A straight horn at the back of the head, swept back and up, as on the Dragon.
        Box(
            "head", (0.22, 0.07, 0.07), (-0.02, 0.245, 0.12 * s), "horn", "horn", tilt=(-0.6, 0, 0)
        ),
        # A fin behind the cheek.
        Box("head", (0.11, 0.11, 0.04), (0.03, 0.12, 0.19 * s), "wing", "membrane"),
    ]
    return bones, boxes


def _yusuf() -> Rig:
    bones = [
        Bone("hips", None, (-0.18, 0.49, 0.0)),
        Bone("belly", "hips", (0.13, 0.01, 0.0)),
        Bone("chest", "belly", (0.2, 0.02, 0.0)),
        Bone("neck_1", "chest", (0.16, 0.09, 0.0), (0.9, 0.0, 0.0)),
        Bone("neck_2", "neck_1", (0.12, 0.0, 0.0), (-0.3, 0.0, 0.0)),
        Bone("head", "neck_2", (0.1, 0.0, 0.0), (-0.6, 0.0, 0.0)),
        Bone("jaw", "head", (0.25, -0.065, 0.0)),
        Bone("tail_1", "hips", (-0.13, 0.03, 0.0), (0.12, 0.0, 0.0)),
        Bone("tail_2", "tail_1", (-0.21, 0.0, 0.0), (-0.15, 0.0, 0.0)),
        Bone("tail_3", "tail_2", (-0.19, 0.0, 0.0), (-0.4, 0.0, 0.0)),
    ]
    boxes = [
        # A round scaly trunk in three pieces, a cream belly and chest, spikes down the back.
        Box("hips", (0.26, 0.24, 0.30), (-0.02, 0.0, 0.0), "drake", "scales"),
        Box("belly", (0.22, 0.26, 0.32), (0.1, 0.0, 0.0), "drake", "scales"),
        Box("belly", (0.34, 0.05, 0.24), (0.06, -0.13, 0.0), "belly", "belly"),
        Box("chest", (0.24, 0.30, 0.34), (0.1, 0.01, 0.0), "drake", "scales"),
        Box("chest", (0.05, 0.24, 0.25), (0.215, -0.01, 0.0), "belly", "belly"),
        Box("hips", (0.08, 0.08, 0.04), (-0.04, 0.135, 0.0), "horn", "horn"),
        Box("belly", (0.08, 0.09, 0.04), (0.1, 0.15, 0.0), "horn", "horn"),
        Box("chest", (0.07, 0.07, 0.04), (0.05, 0.18, 0.0), "horn", "horn"),
        # A short neck and a big head: the face painted on its front, a grinning snout.
        Box("neck_1", (0.16, 0.18, 0.20), (0.07, 0.0, 0.0), "drake", "scales"),
        Box("neck_1", (0.13, 0.04, 0.14), (0.06, -0.09, 0.0), "belly", "belly"),
        Box("neck_2", (0.14, 0.17, 0.19), (0.06, 0.0, 0.0), "drake", "scales"),
        Box("head", (0.34, 0.31, 0.36), (0.13, 0.08, 0.0), "drake", "scales", "face_drake"),
        Box("head", (0.15, 0.13, 0.26), (0.36, 0.01, 0.0), "drake", "scales", "snout"),
        Box("head", (0.06, 0.06, 0.04), (0.01, 0.255, 0.0), "horn", "horn"),  # a crest spike
        # The cream jaw under the snout opens on its hinge, showing the mouth.
        Box("jaw", (0.2, 0.045, 0.24), (0.11, -0.0, 0.0), "belly", "belly"),
        Box("jaw", (0.17, 0.02, 0.18), (0.1, 0.03, 0.0), "mouth"),
        # A tail that thins out and curls up to a glowing ember.
        Box("tail_1", (0.22, 0.17, 0.17), (-0.1, 0.0, 0.0), "drake", "scales"),
        Box("tail_1", (0.06, 0.06, 0.03), (-0.08, 0.11, 0.0), "horn", "horn"),
        Box("tail_2", (0.20, 0.12, 0.12), (-0.1, 0.0, 0.0), "drake", "scales"),
        Box("tail_2", (0.05, 0.05, 0.03), (-0.08, 0.08, 0.0), "horn", "horn"),
        Box("tail_3", (0.18, 0.09, 0.09), (-0.09, 0.0, 0.0), "drake", "scales"),
        Box("tail_3", (0.11, 0.12, 0.11), (-0.22, 0.02, 0.0), "glow_fire"),
        Box("tail_3", (0.06, 0.08, 0.06), (-0.25, 0.11, 0.0), "glow_fire"),
    ]
    for s, side in ((-1, "l"), (1, "r")):
        more_bones, more_boxes = _yusuf_side(s, side)
        bones += more_bones
        boxes += more_boxes
    return Rig("Yusuf", tuple(bones), tuple(boxes))


HUMANOID_RIG = _humanoid()
DRAGON_RIG = _dragon()
YUSUF_RIG = _yusuf()
PROTOTYPES: tuple[Rig, ...] = (HUMANOID_RIG, DRAGON_RIG)
"""Rigs that are not any hero's yet, to try things out on."""
RIG_MODELS: dict[str, Rig] = {"yusuf": YUSUF_RIG}
"""Heroes drawn with a rig instead of their old box model."""


def rig_for(kind: str | None) -> Rig | None:
    return RIG_MODELS.get(kind or "")
