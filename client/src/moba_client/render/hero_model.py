"""Box models: a few cubes per unit, posed every frame (walk swing).

Each hero or structure id can have its own model; unknown ones use the humanoid one.
"""

import math
from dataclasses import dataclass

from pyglm import glm

type Color = tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class Part:
    size: tuple[float, float, float]
    """Box size along (forward, up, side). Models face +x."""
    center: tuple[float, float, float]
    pivot_y: float
    """Height of the joint the part swings around (hip or shoulder)."""
    swing: float
    """How much of the walk swing this part follows (sign = phase)."""
    color: str
    """Colour role: a FIXED_COLORS key, or 'team', 'team_dark' or 'team_glow' (structures,
    and the fallback humanoid)."""
    texture: str = ""
    """Skin tiled over every face (render/skins.py); empty = a plain colour."""
    front: str = ""
    """Skin stretched once over the +x face (a face, a bodice front); empty = `texture`."""
    tilt: float = 0.0
    """Radians the box is turned about its own centre, around the side axis (+ tips its front
    up): for things held at an angle, like a weapon in a fist."""


HUMANOID = (
    Part((0.18, 0.40, 0.18), (0.0, 0.20, -0.10), 0.40, 1.0, "dark"),
    Part((0.18, 0.40, 0.18), (0.0, 0.20, 0.10), 0.40, -1.0, "dark"),
    Part((0.22, 0.42, 0.40), (0.0, 0.61, 0.0), 0.0, 0.0, "team"),
    Part((0.16, 0.40, 0.14), (0.0, 0.62, -0.27), 0.80, -0.8, "team_dark"),
    Part((0.16, 0.40, 0.14), (0.0, 0.62, 0.27), 0.80, 0.8, "team_dark"),
    Part((0.32, 0.32, 0.32), (0.0, 0.99, 0.0), 0.0, 0.0, "light"),
    Part((0.02, 0.06, 0.06), (0.165, 1.01, -0.07), 0.0, 0.0, "eyes"),
    Part((0.02, 0.06, 0.06), (0.165, 1.01, 0.07), 0.0, 0.0, "eyes"),
)

LEG_JOINT = 0.42
ARM_JOINT = 0.86


def _witch_side(side: int) -> tuple[Part, ...]:
    """One arm and one leg of the witch (side -1 = left, 1 = right)."""
    z = 0.23 * side
    leg_z = 0.085 * side
    leg = 1.0 * side * -1  # legs swing opposite to the arm on their side
    arm = 0.6 * side
    return (
        Part((0.13, 0.36, 0.12), (0.0, 0.24, leg_z), LEG_JOINT, leg, "stockings", "stripes"),
        Part((0.18, 0.10, 0.14), (0.02, 0.05, leg_z), LEG_JOINT, leg, "boots", "leather"),
        Part((0.07, 0.05, 0.10), (0.13, 0.035, leg_z), LEG_JOINT, leg, "boots", "leather"),
        Part((0.12, 0.26, 0.11), (0.0, 0.73, z), ARM_JOINT, arm, "robe", "cloth"),  # sleeve
        Part((0.17, 0.11, 0.15), (0.0, 0.565, z), ARM_JOINT, arm, "robe_dark", "trim"),  # cuff
        Part((0.09, 0.08, 0.09), (0.015, 0.48, z), ARM_JOINT, arm, "light"),  # hand
        Part((0.03, 0.03, 0.03), (0.05, 0.47, z + 0.03 * side), ARM_JOINT, arm, "gold"),  # ring
    )


def _drake_leg(x: float, side: int, swing: float, haunch: bool) -> tuple[Part, ...]:
    """One leg of the drake: a scaly leg (a thick haunch at the back), a foot and claws."""
    z = 0.135 * side
    hip = 0.30
    leg = (0.20, 0.25, 0.15) if haunch else (0.14, 0.22, 0.13)
    return (
        Part(leg, (x, 0.07 + leg[1] / 2, z), hip, swing, "drake", "scales"),
        Part((0.18, 0.07, 0.15), (x + 0.02, 0.035, z), hip, swing, "drake_dark", "scales"),
        Part((0.03, 0.035, 0.12), (x + 0.125, 0.0175, z), hip, swing, "horn"),  # claws
    )


def _drake_side(side: int) -> tuple[Part, ...]:
    """What the drake has on each side of its head and back (side -1 = left, 1 = right)."""
    z = side
    return (
        # A horn that sweeps back from the brow and curls up at the tip.
        Part((0.08, 0.12, 0.07), (0.30, 1.02, 0.12 * z), 0.0, 0.0, "horn", "horn"),
        Part((0.08, 0.07, 0.06), (0.23, 1.09, 0.13 * z), 0.0, 0.0, "horn", "horn"),
        Part((0.07, 0.07, 0.05), (0.16, 1.12, 0.14 * z), 0.0, 0.0, "horn", "horn"),
        Part((0.04, 0.06, 0.04), (0.11, 1.16, 0.14 * z), 0.0, 0.0, "horn", "horn"),
        # A fin behind the cheek.
        Part((0.12, 0.12, 0.04), (0.27, 0.86, 0.215 * z), 0.0, 0.0, "wing", "membrane"),
        *_drake_wing(side),
    )


BRUTE_HIP = 0.40
BRUTE_SHOULDER = 0.92


def _brute_leg(side: int) -> tuple[Part, ...]:
    """A short, thick leg with a wide webbed foot and pale claws."""
    z, swing = 0.17 * side, -1.0 * side
    return (
        Part(
            (0.22, 0.34, 0.20), (-0.02, 0.25, z), BRUTE_HIP, swing, "fish", "scales"
        ),  # into the body
        Part((0.28, 0.08, 0.22), (0.02, 0.04, z), BRUTE_HIP, swing, "fish_dark", "scales"),
        Part((0.04, 0.04, 0.18), (0.17, 0.02, z), BRUTE_HIP, swing, "teeth"),
    )


def _brute_arm(side: int) -> tuple[Part, ...]:
    """A long arm hanging down, knuckles near the ground: a heavy shoulder, a fin down the
    forearm."""
    z, swing = side, 0.8 * side
    joint = BRUTE_SHOULDER
    return (
        Part((0.22, 0.18, 0.18), (0.0, 0.86, 0.40 * z), joint, swing, "fish", "scales"),
        Part((0.18, 0.36, 0.17), (0.02, 0.62, 0.42 * z), joint, swing, "fish", "scales"),
        Part((0.22, 0.18, 0.22), (0.04, 0.38, 0.43 * z), joint, swing, "fish_dark", "scales"),
        Part((0.10, 0.16, 0.03), (-0.10, 0.66, 0.51 * z), joint, swing, "fin", "membrane"),
    )


ANCHOR = (  # a huge iron anchor, ring at the back: what Hooker throws (it flies towards +x)
    Part((0.80, 0.10, 0.10), (-0.10, 0.0, 0.0), 0.0, 0.0, "iron", "iron"),  # the shank
    Part((0.08, 0.08, 0.50), (-0.38, 0.0, 0.0), 0.0, 0.0, "iron", "iron"),  # the stock
    Part((0.08, 0.06, 0.20), (-0.56, 0.0, 0.0), 0.0, 0.0, "iron", "iron"),  # the ring
    Part((0.10, 0.06, 0.06), (-0.50, 0.0, -0.08), 0.0, 0.0, "iron", "iron"),
    Part((0.10, 0.06, 0.06), (-0.50, 0.0, 0.08), 0.0, 0.0, "iron", "iron"),
    Part((0.11, 0.11, 0.84), (0.30, 0.0, 0.0), 0.0, 0.0, "iron", "iron"),  # the arms
    Part((0.26, 0.10, 0.12), (0.22, 0.0, -0.40), 0.0, 0.0, "iron", "iron"),  # curving back
    Part((0.26, 0.10, 0.12), (0.22, 0.0, 0.40), 0.0, 0.0, "iron", "iron"),
    Part((0.12, 0.08, 0.20), (0.06, 0.0, -0.42), 0.0, 0.0, "iron", "iron"),  # the flukes
    Part((0.12, 0.08, 0.20), (0.06, 0.0, 0.42), 0.0, 0.0, "iron", "iron"),
)

GRIP = glm.vec3(0.04, 0.38, 0.43)
"""The centre of the right fist, where the anchor is held."""
GRIP_ANGLE = math.radians(45)
"""How far the anchor points up from straight ahead, like a sword in a blocky fist."""

_ANCHOR_IN_HAND: tuple[tuple[tuple[float, float, float], tuple[float, float, float]], ...] = (
    # (size, centre) along the anchor: u from the grip to the crown, v across, w sideways.
    ((0.92, 0.09, 0.09), (0.16, 0.0, 0.0)),  # the shank
    ((0.07, 0.07, 0.34), (-0.22, 0.0, 0.0)),  # the stock, across it
    ((0.14, 0.035, 0.05), (-0.37, 0.055, 0.0)),  # the ring
    ((0.14, 0.035, 0.05), (-0.37, -0.055, 0.0)),
    ((0.035, 0.145, 0.05), (-0.44, 0.0, 0.0)),
    ((0.11, 0.50, 0.11), (0.61, 0.0, 0.0)),  # the crown and its arms
    ((0.30, 0.10, 0.10), (0.48, 0.22, 0.0)),  # curving back towards the ring
    ((0.30, 0.10, 0.10), (0.48, -0.22, 0.0)),
    ((0.14, 0.16, 0.13), (0.33, 0.25, 0.0)),  # the flukes
    ((0.14, 0.16, 0.13), (0.33, -0.25, 0.0)),
)


def _held_anchor() -> tuple[Part, ...]:
    """A huge anchor held in the right fist like a sword, pointing forward and up: the ring
    behind the fist, the crown and flukes out front. It swings with the arm."""
    joint, swing = BRUTE_SHOULDER, 0.8
    cos, sin = math.cos(GRIP_ANGLE), math.sin(GRIP_ANGLE)
    parts: list[Part] = []
    for size, (u, v, w) in _ANCHOR_IN_HAND:
        center = (GRIP.x + u * cos - v * sin, GRIP.y + u * sin + v * cos, GRIP.z + w)
        parts.append(Part(size, center, joint, swing, "iron", "iron", tilt=GRIP_ANGLE))
    return tuple(parts)


BRUTE = (  # Hooker: a hulking deep-sea fish on two legs, a lantern lure, a huge anchor in hand
    *_brute_leg(-1),
    *_brute_leg(1),
    *_brute_arm(-1),
    *_brute_arm(1),
    *_held_anchor(),
    # A barrel of a body: scales, a pale belly and a rope belt.
    Part((0.50, 0.56, 0.64), (0.0, 0.66, 0.0), 0.0, 0.0, "fish", "scales"),
    Part((0.04, 0.46, 0.44), (0.26, 0.63, 0.0), 0.0, 0.0, "fish_belly", "belly"),
    Part((0.53, 0.06, 0.66), (0.0, 0.42, 0.0), 0.0, 0.0, "rope", "trim"),
    *(  # gill slits behind the jaw
        Part((0.02, 0.15, 0.01), (0.06 + 0.06 * i, 0.82, side * 0.322), 0.0, 0.0, "fish_dark")
        for i in range(3)
        for side in (-1, 1)
    ),
    # The head, one with the body: grumpy eyes painted on, a lantern lure on a stalk.
    Part((0.46, 0.30, 0.60), (0.03, 1.08, 0.0), 0.0, 0.0, "fish", "scales", "face_fish"),
    Part((0.035, 0.24, 0.035), (0.06, 1.35, 0.0), 0.0, 0.0, "fish_dark"),
    Part((0.20, 0.035, 0.035), (0.14, 1.47, 0.0), 0.0, 0.0, "fish_dark"),
    Part((0.035, 0.08, 0.035), (0.24, 1.43, 0.0), 0.0, 0.0, "fish_dark"),
    Part((0.10, 0.10, 0.10), (0.24, 1.35, 0.0), 0.0, 0.0, "glow_lure"),
    # A huge underbite: the jaw juts out, teeth up from it and down from the head.
    Part((0.03, 0.09, 0.54), (0.255, 0.885, 0.0), 0.0, 0.0, "mouth"),
    Part((0.16, 0.12, 0.62), (0.22, 0.78, 0.0), 0.0, 0.0, "fish_belly", "belly"),
    *(Part((0.04, 0.06, 0.05), (0.27, 0.905, z), 0.0, 0.0, "teeth") for z in (-0.16, 0.0, 0.16)),
    *(Part((0.04, 0.07, 0.05), (0.28, 0.875, z), 0.0, 0.0, "teeth") for z in (-0.08, 0.08)),
    Part((0.05, 0.11, 0.05), (0.28, 0.895, -0.26), 0.0, 0.0, "teeth"),  # tusks
    Part((0.05, 0.11, 0.05), (0.28, 0.895, 0.26), 0.0, 0.0, "teeth"),
    # Fins: on the back, the sides of the head, and a fish's tail.
    Part((0.24, 0.10, 0.04), (-0.10, 1.28, 0.0), 0.0, 0.0, "fin", "membrane"),
    Part((0.16, 0.08, 0.04), (-0.16, 1.37, 0.0), 0.0, 0.0, "fin", "membrane"),
    Part((0.06, 0.30, 0.04), (-0.27, 0.80, 0.0), 0.0, 0.0, "fin", "membrane"),
    Part((0.16, 0.14, 0.04), (-0.06, 1.05, -0.32), 0.0, 0.0, "fin", "membrane"),
    Part((0.16, 0.14, 0.04), (-0.06, 1.05, 0.32), 0.0, 0.0, "fin", "membrane"),
    Part((0.14, 0.12, 0.14), (-0.31, 0.44, 0.0), 0.0, 0.0, "fish", "scales"),
    Part((0.06, 0.26, 0.32), (-0.40, 0.50, 0.0), 0.0, 0.0, "fin", "membrane"),
    # Barnacles crusted on the shoulders and head.
    Part((0.08, 0.05, 0.08), (-0.10, 0.955, 0.20), 0.0, 0.0, "barnacle", "horn"),
    Part((0.06, 0.04, 0.06), (0.04, 0.95, -0.24), 0.0, 0.0, "barnacle", "horn"),
    Part((0.05, 0.05, 0.05), (-0.17, 0.955, -0.14), 0.0, 0.0, "barnacle", "horn"),
    Part((0.06, 0.04, 0.06), (-0.08, 1.25, 0.16), 0.0, 0.0, "barnacle", "horn"),
)


KNIGHT_HIP = 0.26
KNIGHT_SHOULDER = 0.60
SWORD_ANGLE = math.radians(45)
_SWORD_IN_HAND = (
    # (size, centre, colour, skin) along the sword: u from the grip to the point, v across.
    ((0.38, 0.05, 0.025), (0.25, 0.0), "steel", "plate"),  # the blade
    ((0.06, 0.02, 0.03), (0.47, 0.0), "steel", "plate"),  # its point
    ((0.03, 0.16, 0.05), (0.06, 0.0), "gold", ""),  # the cross guard
    ((0.09, 0.035, 0.035), (0.0, 0.0), "belt", "leather"),  # the grip
    ((0.04, 0.05, 0.05), (-0.06, 0.0), "gold", ""),  # the pommel
)


def _knight_leg(side: int) -> tuple[Part, ...]:
    z, swing = 0.075 * side, -1.0 * side
    return (
        Part((0.11, 0.21, 0.10), (0.0, 0.135, z), KNIGHT_HIP, swing, "steel", "plate"),
        Part((0.15, 0.06, 0.11), (0.02, 0.03, z), KNIGHT_HIP, swing, "steel_dark", "plate"),
    )


def _knight_arm(side: int) -> tuple[Part, ...]:
    """An armoured arm with a pauldron; the left one carries a shield in front."""
    z, swing = 0.195 * side, 0.8 * side
    j = KNIGHT_SHOULDER
    parts = [
        Part((0.15, 0.08, 0.13), (0.0, 0.565, z), j, swing, "steel", "plate"),  # pauldron
        Part((0.09, 0.22, 0.09), (0.0, 0.45, z), j, swing, "steel", "plate"),
        Part((0.10, 0.07, 0.10), (0.0, 0.33, z), j, swing, "steel_dark", "plate"),  # gauntlet
    ]
    if side < 0:
        shield = Part((0.03, 0.26, 0.20), (0.09, 0.40, z), j, swing, "team", "plate", "shield")
        parts.append(shield)
    return tuple(parts)


def _knight_sword() -> tuple[Part, ...]:
    """A short sword in the right fist, pointing forward and up."""
    grip = glm.vec3(0.0, 0.33, 0.195)
    cos, sin = math.cos(SWORD_ANGLE), math.sin(SWORD_ANGLE)
    return tuple(
        Part(
            size,
            (grip.x + u * cos - v * sin, grip.y + u * sin + v * cos, grip.z),
            KNIGHT_SHOULDER,
            0.8,
            color,
            skin,
            tilt=SWORD_ANGLE,
        )
        for size, (u, v), color, skin in _SWORD_IN_HAND
    )


KNIGHT = (  # a minion: a small knight in a big helmet, sword and shield, a tabard in team colour
    *_knight_leg(-1),
    *_knight_leg(1),
    *_knight_arm(-1),
    *_knight_arm(1),
    *_knight_sword(),
    Part((0.22, 0.25, 0.30), (0.0, 0.43, 0.0), 0.0, 0.0, "steel", "plate"),  # breastplate
    Part((0.02, 0.30, 0.16), (0.115, 0.37, 0.0), 0.0, 0.0, "team", "cloth"),  # tabard
    Part((0.02, 0.30, 0.16), (-0.115, 0.37, 0.0), 0.0, 0.0, "team", "cloth"),
    Part((0.235, 0.04, 0.31), (0.0, 0.31, 0.0), 0.0, 0.0, "belt", "leather"),
    Part((0.02, 0.05, 0.06), (0.12, 0.31, 0.0), 0.0, 0.0, "gold"),  # buckle
    Part((0.27, 0.27, 0.27), (0.0, 0.70, 0.0), 0.0, 0.0, "steel", "plate", "visor"),  # helm
    Part((0.28, 0.03, 0.28), (0.0, 0.58, 0.0), 0.0, 0.0, "steel_dark", "plate"),  # its rim
    Part((0.03, 0.03, 0.28), (0.0, 0.85, 0.0), 0.0, 0.0, "steel_dark", "plate"),  # its ridge
    Part((0.10, 0.06, 0.05), (0.03, 0.87, 0.0), 0.0, 0.0, "team", "cloth"),  # a plume
    Part((0.10, 0.07, 0.05), (-0.06, 0.90, 0.0), 0.0, 0.0, "team", "cloth"),
    Part((0.08, 0.09, 0.05), (-0.13, 0.86, 0.0), 0.0, 0.0, "team_dark", "cloth"),
)


WING_COLUMNS = 8
WING_FINGERS = (3, 6)
"""Columns where a finger bone runs down to a point of the scalloped trailing edge."""


def _drake_wing(side: int) -> tuple[Part, ...]:
    """A bat-like wing raised up and back from the shoulder, splaying out as it goes, built
    in thin columns: a scaly arm along its top edge, the membrane under it, finger bones down
    to the points of its scalloped edge, and a claw at the tip."""
    parts = [Part((0.08, 0.08, 0.06), (0.03, 0.62, 0.17 * side), 0.0, 0.0, "drake", "scales")]
    for i in range(WING_COLUMNS):
        x, z = 0.02 - 0.045 * i, (0.19 + 0.008 * i) * side  # overlapping: one surface
        top = 0.70 + 0.065 * i
        bottom = 0.56 + 0.04 * i + 0.09 * math.sin(math.pi * i / 3) ** 2
        middle = (top + bottom) / 2
        parts.append(
            Part((0.047, top - bottom, 0.035), (x, middle, z), 0.0, 0.0, "wing", "membrane")
        )
        arm = (0.047, 0.08, 0.05)  # tall enough to meet the next column's: one arm
        parts.append(Part(arm, (x, top, z), 0.0, 0.0, "drake", "scales"))
        if i in WING_FINGERS:
            parts.append(Part((0.02, top - bottom, 0.04), (x, middle, z), 0.0, 0.0, "drake_dark"))
    last = WING_COLUMNS - 1
    tip = (0.02 - 0.045 * last - 0.02, 0.70 + 0.065 * last + 0.07, (0.19 + 0.008 * last) * side)
    parts.append(Part((0.04, 0.07, 0.04), tip, 0.0, 0.0, "horn"))
    return tuple(parts)


DRAKE = (  # Yusuf: a young red fire drake, all head and horns, with an ember in its tail
    *_drake_leg(0.17, -1, 1.0, False),
    *_drake_leg(0.17, 1, -1.0, False),
    *_drake_leg(-0.17, -1, -1.0, True),
    *_drake_leg(-0.17, 1, 1.0, True),
    # Body: a round scaly trunk, a cream belly and chest in plates, spikes down the back.
    Part((0.50, 0.30, 0.34), (0.0, 0.42, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.42, 0.04, 0.27), (0.0, 0.265, 0.0), 0.0, 0.0, "belly", "belly"),
    Part((0.05, 0.27, 0.25), (0.25, 0.43, 0.0), 0.0, 0.0, "belly", "belly"),
    Part((0.07, 0.07, 0.04), (0.10, 0.60, 0.0), 0.0, 0.0, "horn", "horn"),
    Part((0.08, 0.09, 0.04), (-0.04, 0.61, 0.0), 0.0, 0.0, "horn", "horn"),
    Part((0.07, 0.07, 0.04), (-0.17, 0.60, 0.0), 0.0, 0.0, "horn", "horn"),
    # Neck and a big head: the face painted on its front, a snout with a smile, a cream jaw.
    Part((0.18, 0.20, 0.22), (0.24, 0.62, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.40, 0.36, 0.40), (0.36, 0.80, 0.0), 0.0, 0.0, "drake", "scales", "face_drake"),
    Part((0.16, 0.15, 0.28), (0.63, 0.705, 0.0), 0.0, 0.0, "drake", "scales", "snout"),
    Part((0.20, 0.04, 0.26), (0.61, 0.62, 0.0), 0.0, 0.0, "belly", "belly"),
    Part((0.06, 0.06, 0.04), (0.24, 1.0, 0.0), 0.0, 0.0, "horn", "horn"),  # a crest spike
    *_drake_side(-1),
    *_drake_side(1),
    # A tail that thins out and curls up to a glowing ember, spikes along its top.
    Part((0.20, 0.17, 0.17), (-0.33, 0.40, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.18, 0.12, 0.12), (-0.51, 0.34, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.16, 0.09, 0.09), (-0.67, 0.33, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.09, 0.10, 0.08), (-0.78, 0.39, 0.0), 0.0, 0.0, "drake", "scales"),
    Part((0.06, 0.06, 0.03), (-0.34, 0.51, 0.0), 0.0, 0.0, "horn", "horn"),
    Part((0.05, 0.05, 0.03), (-0.52, 0.42, 0.0), 0.0, 0.0, "horn", "horn"),
    Part((0.11, 0.12, 0.11), (-0.83, 0.48, 0.0), 0.0, 0.0, "glow_fire"),
    Part((0.06, 0.08, 0.06), (-0.85, 0.57, 0.0), 0.0, 0.0, "glow_fire"),
)


SORCERESS = (  # Zalim Büşra: a blonde witch in deep violet, with a tall bent hat
    *_witch_side(-1),
    *_witch_side(1),
    # Dress: a flared skirt in two tiers, a trimmed hem, a corseted bodice and a belt.
    Part((0.42, 0.18, 0.48), (0.0, 0.27, 0.0), 0.0, 0.0, "robe", "cloth"),
    Part((0.44, 0.045, 0.50), (0.0, 0.19, 0.0), 0.0, 0.0, "robe_dark", "trim"),
    Part((0.34, 0.18, 0.40), (0.0, 0.45, 0.0), 0.0, 0.0, "robe", "cloth"),
    Part((0.22, 0.30, 0.34), (0.0, 0.69, 0.0), 0.0, 0.0, "robe_dark", "cloth", "corset"),
    Part((0.24, 0.055, 0.36), (0.0, 0.555, 0.0), 0.0, 0.0, "belt", "leather"),
    Part((0.02, 0.06, 0.08), (0.125, 0.555, 0.0), 0.0, 0.0, "gold"),  # buckle
    Part((0.03, 0.06, 0.06), (0.118, 0.80, 0.0), 0.0, 0.0, "glow_violet"),  # brooch
    Part((0.20, 0.03, 0.40), (0.0, 0.855, 0.0), 0.0, 0.0, "gold", "trim"),  # shoulder chain
    # A big head, its face painted on the front; blonde hair down the back and sides.
    Part((0.32, 0.32, 0.32), (0.0, 1.03, 0.0), 0.0, 0.0, "light", "", "face_witch"),
    # The hair wraps the head (top, sides, back), stopping just behind the face, so a thin
    # frame of it shows around the face; it falls down the back, and two tresses over the
    # shoulders.
    Part((0.335, 0.35, 0.345), (-0.0125, 1.035, 0.0), 0.0, 0.0, "hair", "hair"),
    Part((0.10, 0.46, 0.36), (-0.13, 0.95, 0.0), 0.0, 0.0, "hair", "hair"),
    Part((0.06, 0.20, 0.06), (0.09, 0.80, -0.135), 0.0, 0.0, "hair", "hair"),
    Part((0.06, 0.20, 0.06), (0.09, 0.80, 0.135), 0.0, 0.0, "hair", "hair"),
    # The hat: a wide brim, a band with a buckle, and a cone that leans back and droops.
    Part((0.56, 0.04, 0.56), (-0.01, 1.205, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.36, 0.06, 0.36), (-0.01, 1.255, 0.0), 0.0, 0.0, "robe", "trim"),
    Part((0.02, 0.07, 0.09), (0.175, 1.255, 0.0), 0.0, 0.0, "gold"),
    Part((0.32, 0.12, 0.32), (-0.02, 1.345, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.24, 0.12, 0.24), (-0.05, 1.465, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.17, 0.11, 0.17), (-0.09, 1.58, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.11, 0.09, 0.11), (-0.14, 1.675, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.11, 0.06, 0.07), (-0.22, 1.71, 0.0), 0.0, 0.0, "hat", "hat"),
    Part((0.05, 0.05, 0.05), (-0.29, 1.69, 0.0), 0.0, 0.0, "glow_violet"),  # a charm on the tip
)


def _still(
    size: tuple[float, float, float], center: tuple[float, float, float], color: str
) -> Part:
    return Part(size, center, 0.0, 0.0, color)


TURRET = (  # stone tower, timber frame, battlements and a floating team crystal on top
    _still((1.9, 0.3, 1.9), (0.0, 0.15, 0.0), "stone_dark"),
    _still((1.3, 1.6, 1.3), (0.0, 1.1, 0.0), "stone"),
    *(
        _still((0.24, 1.7, 0.24), (sx * 0.62, 1.15, sz * 0.62), "wood_dark")
        for sx in (-1, 1)
        for sz in (-1, 1)
    ),
    _still((1.44, 0.16, 1.44), (0.0, 1.8, 0.0), "wood_dark"),
    _still((1.7, 0.22, 1.7), (0.0, 2.0, 0.0), "stone_dark"),
    *(
        _still((0.36, 0.34, 0.36), (sx * 0.67, 2.28, sz * 0.67), "stone")
        for sx in (-1, 1)
        for sz in (-1, 1)
    ),
    _still((0.6, 0.16, 0.6), (0.0, 2.19, 0.0), "metal"),  # the crystal's cradle
    _still((0.46, 0.62, 0.46), (0.0, 2.75, 0.0), "team_glow"),
    _still((0.26, 0.26, 0.26), (0.0, 3.2, 0.0), "team_glow"),
    _still((0.05, 0.7, 0.5), (0.67, 1.2, 0.0), "team"),  # banners on two sides
    _still((0.5, 0.7, 0.05), (0.0, 1.2, 0.67), "team"),
)

DUMMY = (  # a straw training dummy on a post: a target on its chest, a scarf in team colour
    _still((0.40, 0.06, 0.10), (0.0, 0.03, 0.0), "wood_dark"),  # the stand's feet
    _still((0.10, 0.06, 0.40), (0.0, 0.03, 0.0), "wood_dark"),
    _still((0.07, 0.44, 0.07), (0.0, 0.28, 0.0), "wood"),  # the post
    Part((0.26, 0.38, 0.30), (0.0, 0.66, 0.0), 0.0, 0.0, "sack", "burlap", "bullseye"),
    Part((0.27, 0.04, 0.31), (0.0, 0.50, 0.0), 0.0, 0.0, "rope", "trim"),  # tied at the waist
    _still((0.06, 0.05, 0.08), (0.0, 0.455, 0.06), "straw"),  # straw poking out under it
    _still((0.05, 0.06, 0.06), (0.0, 0.45, -0.07), "straw"),
    _still((0.06, 0.06, 0.66), (0.0, 0.76, 0.0), "wood"),  # the crossbar arms
    Part((0.11, 0.11, 0.10), (0.0, 0.76, -0.24), 0.0, 0.0, "sack", "burlap"),  # stuffed sleeves
    Part((0.11, 0.11, 0.10), (0.0, 0.76, 0.24), 0.0, 0.0, "sack", "burlap"),
    _still((0.06, 0.09, 0.05), (0.0, 0.76, -0.355), "straw"),
    _still((0.06, 0.09, 0.05), (0.0, 0.76, 0.355), "straw"),
    _still((0.28, 0.05, 0.32), (0.0, 0.875, 0.0), "team"),  # the scarf, and its loose end
    _still((0.03, 0.16, 0.07), (-0.15, 0.80, 0.07), "team_dark"),
    Part((0.26, 0.26, 0.26), (0.0, 1.03, 0.0), 0.0, 0.0, "sack", "burlap", "face_dummy"),
    _still((0.04, 0.06, 0.12), (0.0, 1.18, 0.0), "straw"),  # a tuft on top
)

TURRET_RUBBLE = (
    _still((1.9, 0.3, 1.9), (0.0, 0.15, 0.0), "stone_dark"),
    _still((1.2, 0.5, 1.0), (-0.1, 0.5, 0.15), "stone"),
    _still((0.5, 0.35, 0.6), (0.45, 0.45, -0.4), "stone"),
    _still((0.24, 0.9, 0.24), (-0.62, 0.6, -0.62), "wood_dark"),
    _still((0.6, 0.3, 0.5), (0.2, 0.82, 0.0), "stone_dark"),
)

MODELS: dict[str, tuple[Part, ...]] = {
    "yusuf": DRAKE,
    "hooker": BRUTE,
    "zalim_busra": SORCERESS,
    "turret": TURRET,
    "dummy": DUMMY,
    "knight": KNIGHT,
}
WRECKS: dict[str, tuple[Part, ...]] = {"turret": TURRET_RUBBLE}
"""What a dead structure leaves behind."""
MAX_PARTS = max(len(m) for m in (*MODELS.values(), HUMANOID))

LIGHT: Color = (0.93, 0.80, 0.62)
DARK: Color = (0.22, 0.22, 0.30)
EYES: Color = (0.10, 0.08, 0.12)
METAL: Color = (0.62, 0.64, 0.68)
GLOW: Color = (1.0, 0.85, 0.35)
MAX_SWING = math.radians(35)


def model_for(hero: str | None) -> tuple[Part, ...]:
    return MODELS.get(hero or "", HUMANOID)


def part_emissive(part: Part) -> float:
    """1 for parts that glow (ignore lighting)."""
    return (
        1.0 if part.color in ("glow", "team_glow", "glow_violet", "glow_fire", "glow_lure") else 0.0
    )


FIXED_COLORS: dict[str, Color] = {
    "light": LIGHT,
    "dark": DARK,
    "eyes": EYES,
    "metal": METAL,
    "glow": GLOW,
    "stone": (0.66, 0.64, 0.60),
    "stone_dark": (0.44, 0.43, 0.42),
    "wood": (0.58, 0.42, 0.27),
    "wood_dark": (0.33, 0.23, 0.16),
    # Heroes have their own colours, so you can tell who is who; the team shows in their
    # outline, ring and health bar instead.
    "drake": (0.84, 0.20, 0.15),  # Yusuf: a red drake, cream horns and belly, gold wings
    "drake_dark": (0.52, 0.11, 0.11),
    "belly": (0.98, 0.80, 0.50),
    "horn": (0.96, 0.88, 0.70),
    "wing": (0.98, 0.62, 0.22),
    "fish": (0.22, 0.50, 0.56),  # Hooker: a deep teal fish, a pale belly, coral fins
    "fish_dark": (0.13, 0.32, 0.38),
    "fish_belly": (0.82, 0.88, 0.78),
    "fin": (0.96, 0.52, 0.38),
    "barnacle": (0.84, 0.80, 0.70),
    "teeth": (0.96, 0.94, 0.86),
    "mouth": (0.30, 0.06, 0.10),
    "iron": (0.40, 0.42, 0.46),
    "chain": (0.24, 0.25, 0.29),
    "steel": (0.64, 0.66, 0.72),  # minion knights
    "steel_dark": (0.40, 0.42, 0.48),  # the thrown anchor's chain: darker than the anchor
    "glow_lure": (0.45, 1.0, 0.80),
    "robe": (0.48, 0.26, 0.66),  # Zalim Büşra: deep violet, plum and gold
    "robe_dark": (0.32, 0.16, 0.44),
    "hat": (0.36, 0.24, 0.46),
    "belt": (0.36, 0.24, 0.20),
    "stockings": (0.78, 0.74, 0.80),
    "gold": (0.95, 0.76, 0.32),
    "hair": (0.94, 0.78, 0.44),  # golden blonde: bright against the violet
    "boots": (0.30, 0.20, 0.24),
    "glow_violet": (0.85, 0.45, 1.0),
    "glow_fire": (1.0, 0.55, 0.12),
    "sack": (0.80, 0.68, 0.48),  # the training dummy: burlap, rope and straw
    "rope": (0.62, 0.48, 0.30),
    "straw": (0.94, 0.82, 0.42),
}


def part_color(part: Part, team_color: Color) -> Color:
    if part.color == "team":
        return team_color
    if part.color == "team_glow":  # saturated: bloom turns pale colours white
        brightest = max(team_color)
        return (team_color[0] / brightest, team_color[1] / brightest, team_color[2] / brightest)
    if part.color == "team_dark":
        return (team_color[0] * 0.72, team_color[1] * 0.72, team_color[2] * 0.72)
    return FIXED_COLORS.get(part.color, DARK)


@dataclass(frozen=True, slots=True)
class Frame:
    """One moment of an animation: how far each part turns about its joint, and how the
    whole model is moved (render/animation.py makes these)."""

    limbs: tuple[float, ...] = ()
    """Per part, in model order: radians about its joint, + swings it forward. Parts past
    the end of the tuple do not turn."""
    lift: float = 0.0
    """Raises the whole model."""
    forward: float = 0.0
    """Moves the whole model along its facing (a lunge)."""
    pitch: float = 0.0
    """Tilts the whole model about its feet, + lifts the front."""
    roll: float = 0.0
    """Tips the whole model over sideways about its feet."""


def walk_frame(parts: tuple[Part, ...], swing: float) -> Frame:
    """The walk cycle at a swing value (-1..1)."""
    return Frame(tuple(swing * part.swing * MAX_SWING for part in parts))


def pose(
    parts: tuple[Part, ...], x: float, z: float, facing: float, swing: float, y: float = 0.0
) -> list[glm.mat4]:
    """Model matrix of every part (for a unit cube centred on the origin), walking.

    facing: radians on the ground plane (0 = +x, towards +z); swing: -1..1 walk phase;
    y: height of the ground under the unit.
    """
    return pose_frame(parts, x, z, facing, walk_frame(parts, swing), y)


def pose_frame(
    parts: tuple[Part, ...], x: float, z: float, facing: float, frame: Frame, y: float = 0.0
) -> list[glm.mat4]:
    """Model matrix of every part, in any animation frame."""
    base = glm.translate(glm.vec3(x, y + frame.lift, z))
    # Ground angle (towards +z) becomes a rotation about -y in world space.
    base = glm.rotate(base, -facing, glm.vec3(0.0, 1.0, 0.0))
    if frame.forward:
        base = glm.translate(base, glm.vec3(frame.forward, 0.0, 0.0))
    if frame.roll:
        base = glm.rotate(base, frame.roll, glm.vec3(1.0, 0.0, 0.0))
    if frame.pitch:
        base = glm.rotate(base, frame.pitch, glm.vec3(0.0, 0.0, 1.0))
    matrices: list[glm.mat4] = []
    for i, part in enumerate(parts):
        m = base
        angle = frame.limbs[i] if i < len(frame.limbs) else 0.0
        if angle:
            pivot = glm.vec3(0.0, part.pivot_y, 0.0)
            m = glm.translate(m, pivot)
            m = glm.rotate(m, angle, glm.vec3(0.0, 0.0, 1.0))
            m = glm.translate(m, -pivot)
        m = glm.translate(m, glm.vec3(*part.center))
        if part.tilt:
            m = glm.rotate(m, part.tilt, glm.vec3(0.0, 0.0, 1.0))
        matrices.append(glm.scale(m, glm.vec3(*part.size)))
    return matrices


class WalkAnimator:
    """Tracks how far each unit walked to drive its swing."""

    STRIDE = 1.1  # cells per full swing cycle

    def __init__(self) -> None:
        self._last: dict[int, tuple[float, float]] = {}
        self._phase: dict[int, float] = {}
        self._amount: dict[int, float] = {}

    def update(self, unit_id: int, x: float, z: float, dt: float) -> float:
        """Swing value (-1..1) for this unit this frame."""
        lx, lz = self._last.get(unit_id, (x, z))
        moved = math.hypot(x - lx, z - lz)
        self._last[unit_id] = (x, z)
        phase = self._phase.get(unit_id, 0.0) + moved / self.STRIDE * math.tau
        self._phase[unit_id] = phase
        walking = moved > 1e-4
        amount = self._amount.get(unit_id, 0.0)
        amount += ((1.0 if walking else 0.0) - amount) * min(1.0, dt * 10.0)
        self._amount[unit_id] = amount
        return math.sin(phase) * amount

    def forget_except(self, alive: set[int]) -> None:
        for table in (self._last, self._phase, self._amount):
            for uid in [u for u in table if u not in alive]:
                del table[uid]
