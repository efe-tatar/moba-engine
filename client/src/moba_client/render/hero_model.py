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


SORCERESS = (  # Zalim Büşra: a sorceress in violet and gold, with a long black braid
    Part((0.14, 0.30, 0.14), (0.0, 0.15, -0.08), 0.30, 1.0, "boots"),
    Part((0.14, 0.30, 0.14), (0.0, 0.15, 0.08), 0.30, -1.0, "boots"),
    Part((0.36, 0.34, 0.42), (0.0, 0.42, 0.0), 0.0, 0.0, "violet"),  # skirt
    Part((0.40, 0.06, 0.46), (0.0, 0.27, 0.0), 0.0, 0.0, "gold"),  # hem
    Part((0.22, 0.30, 0.30), (0.0, 0.72, 0.0), 0.0, 0.0, "violet_dark"),  # bodice
    Part((0.24, 0.05, 0.32), (0.0, 0.59, 0.0), 0.0, 0.0, "gold"),  # belt
    Part((0.26, 0.06, 0.40), (0.0, 0.88, 0.0), 0.0, 0.0, "gold"),  # collar
    Part((0.12, 0.34, 0.10), (0.0, 0.70, -0.21), 0.86, -0.6, "violet"),
    Part((0.12, 0.34, 0.10), (0.0, 0.70, 0.21), 0.86, 0.6, "violet"),
    Part((0.10, 0.08, 0.10), (0.02, 0.50, -0.21), 0.86, -0.6, "light"),  # hands
    Part((0.10, 0.08, 0.10), (0.02, 0.50, 0.21), 0.86, 0.6, "light"),
    Part((0.28, 0.28, 0.28), (0.0, 1.05, 0.0), 0.0, 0.0, "light"),  # head
    Part((0.18, 0.30, 0.32), (-0.07, 1.10, 0.0), 0.0, 0.0, "hair"),
    Part((0.30, 0.08, 0.32), (0.0, 1.22, 0.0), 0.0, 0.0, "hair"),
    Part((0.08, 0.36, 0.08), (-0.18, 0.84, 0.0), 0.0, 0.0, "hair"),  # braid
    Part((0.06, 0.06, 0.06), (-0.18, 0.64, 0.0), 0.0, 0.0, "gold"),  # braid clasp
    Part((0.04, 0.06, 0.24), (0.13, 1.24, 0.0), 0.0, 0.0, "gold"),  # circlet
    Part((0.03, 0.05, 0.05), (0.135, 1.25, 0.0), 0.0, 0.0, "glow_violet"),  # its gem
    Part((0.02, 0.05, 0.05), (0.145, 1.06, -0.06), 0.0, 0.0, "eyes"),
    Part((0.02, 0.05, 0.05), (0.145, 1.06, 0.06), 0.0, 0.0, "eyes"),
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
    "violet": (0.50, 0.26, 0.72),  # Zalim Büşra
    "violet_dark": (0.30, 0.15, 0.46),
    "gold": (0.95, 0.76, 0.32),
    "hair": (0.10, 0.08, 0.12),
    "boots": (0.20, 0.13, 0.22),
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
