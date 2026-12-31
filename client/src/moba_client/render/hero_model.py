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

DRAKE = (  # Yusuf: a dog-like fire drake on four legs
    Part((0.12, 0.26, 0.12), (0.20, 0.13, -0.13), 0.26, 1.0, "drake_dark"),
    Part((0.12, 0.26, 0.12), (0.20, 0.13, 0.13), 0.26, -1.0, "drake_dark"),
    Part((0.12, 0.26, 0.12), (-0.20, 0.13, -0.13), 0.26, -1.0, "drake_dark"),
    Part((0.12, 0.26, 0.12), (-0.20, 0.13, 0.13), 0.26, 1.0, "drake_dark"),
    Part((0.62, 0.30, 0.36), (0.0, 0.40, 0.0), 0.0, 0.0, "drake"),
    Part((0.50, 0.06, 0.26), (0.0, 0.26, 0.0), 0.0, 0.0, "light"),  # belly
    Part((0.36, 0.30, 0.32), (0.40, 0.66, 0.0), 0.0, 0.0, "drake"),  # head
    Part((0.18, 0.14, 0.22), (0.64, 0.60, 0.0), 0.0, 0.0, "light"),  # snout
    Part((0.04, 0.04, 0.04), (0.735, 0.64, -0.05), 0.0, 0.0, "eyes"),  # nostrils
    Part((0.04, 0.04, 0.04), (0.735, 0.64, 0.05), 0.0, 0.0, "eyes"),
    Part((0.02, 0.07, 0.07), (0.585, 0.72, -0.09), 0.0, 0.0, "eyes"),
    Part((0.02, 0.07, 0.07), (0.585, 0.72, 0.09), 0.0, 0.0, "eyes"),
    Part((0.10, 0.20, 0.06), (0.32, 0.72, -0.19), 0.0, 0.0, "drake_dark"),  # floppy ears
    Part((0.10, 0.20, 0.06), (0.32, 0.72, 0.19), 0.0, 0.0, "drake_dark"),
    Part((0.22, 0.03, 0.16), (-0.02, 0.57, -0.25), 0.0, 0.0, "drake_dark"),  # little wings
    Part((0.22, 0.03, 0.16), (-0.02, 0.57, 0.25), 0.0, 0.0, "drake_dark"),
    Part((0.36, 0.10, 0.10), (-0.46, 0.46, 0.0), 0.0, 0.0, "drake"),  # tail
    Part((0.10, 0.12, 0.12), (-0.66, 0.50, 0.0), 0.0, 0.0, "light"),  # tail tip
)

ROBOT = (  # Hooker: heavy steam robot with a hook arm
    Part((0.20, 0.44, 0.20), (0.0, 0.22, -0.13), 0.44, 1.0, "metal"),
    Part((0.20, 0.44, 0.20), (0.0, 0.22, 0.13), 0.44, -1.0, "metal"),
    Part((0.36, 0.50, 0.56), (0.0, 0.70, 0.0), 0.0, 0.0, "robot"),
    Part((0.38, 0.10, 0.58), (0.0, 0.48, 0.0), 0.0, 0.0, "dark"),  # belt
    Part((0.26, 0.24, 0.30), (0.02, 1.07, 0.0), 0.0, 0.0, "metal"),  # head
    Part((0.02, 0.06, 0.22), (0.155, 1.09, 0.0), 0.0, 0.0, "glow"),  # visor
    Part((0.10, 0.26, 0.10), (-0.14, 1.12, 0.17), 0.0, 0.0, "dark"),  # chimney
    Part((0.16, 0.46, 0.16), (0.0, 0.66, -0.36), 0.88, -0.8, "metal"),  # left arm
    Part((0.22, 0.48, 0.22), (0.0, 0.64, 0.39), 0.88, 0.8, "robot_dark"),  # hook arm
    Part((0.26, 0.08, 0.08), (0.08, 0.36, 0.39), 0.88, 0.8, "dark"),  # the hook
    Part((0.08, 0.16, 0.08), (0.19, 0.42, 0.39), 0.88, 0.8, "dark"),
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


SORCERESS = (  # Zalim Büşra: a blonde witch in deep violet, with a tall bent hat and a high collar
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
    # Cape from the shoulders, and its tall collar standing up behind the head.
    Part((0.05, 0.64, 0.42), (-0.135, 0.53, 0.0), 0.0, 0.0, "cape", "velvet"),
    Part((0.06, 0.18, 0.48), (-0.15, 0.22, 0.0), 0.0, 0.0, "cape", "velvet"),
    Part((0.04, 0.22, 0.44), (-0.12, 0.95, 0.0), 0.0, 0.0, "cape", "velvet"),
    Part((0.16, 0.17, 0.04), (-0.04, 0.93, -0.215), 0.0, 0.0, "cape", "velvet"),
    Part((0.16, 0.17, 0.04), (-0.04, 0.93, 0.215), 0.0, 0.0, "cape", "velvet"),
    Part((0.20, 0.03, 0.40), (0.0, 0.855, 0.0), 0.0, 0.0, "gold", "trim"),  # shoulder chain
    # A big head, its face painted on the front; long dark hair down the back and sides.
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

TURRET_RUBBLE = (
    _still((1.9, 0.3, 1.9), (0.0, 0.15, 0.0), "stone_dark"),
    _still((1.2, 0.5, 1.0), (-0.1, 0.5, 0.15), "stone"),
    _still((0.5, 0.35, 0.6), (0.45, 0.45, -0.4), "stone"),
    _still((0.24, 0.9, 0.24), (-0.62, 0.6, -0.62), "wood_dark"),
    _still((0.6, 0.3, 0.5), (0.2, 0.82, 0.0), "stone_dark"),
)

MODELS: dict[str, tuple[Part, ...]] = {
    "yusuf": DRAKE,
    "hooker": ROBOT,
    "zalim_busra": SORCERESS,
    "turret": TURRET,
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
    return 1.0 if part.color in ("glow", "team_glow", "glow_violet") else 0.0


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
    "drake": (0.95, 0.50, 0.18),  # Yusuf: orange fire drake
    "drake_dark": (0.66, 0.26, 0.11),
    "robot": (0.86, 0.70, 0.24),  # Hooker: mustard work robot
    "robot_dark": (0.52, 0.41, 0.16),
    "robe": (0.48, 0.26, 0.66),  # Zalim Büşra: deep violet, plum and gold
    "robe_dark": (0.32, 0.16, 0.44),
    "cape": (0.40, 0.17, 0.42),
    "hat": (0.36, 0.24, 0.46),
    "belt": (0.36, 0.24, 0.20),
    "stockings": (0.78, 0.74, 0.80),
    "gold": (0.95, 0.76, 0.32),
    "hair": (0.94, 0.78, 0.44),  # golden blonde: bright against the violet
    "boots": (0.30, 0.20, 0.24),
    "glow_violet": (0.85, 0.45, 1.0),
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
