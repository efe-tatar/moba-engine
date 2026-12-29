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
    """Colour role: a FIXED_COLORS key, 'team', 'team_dark' or 'team_glow'."""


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
    Part((0.12, 0.26, 0.12), (0.20, 0.13, -0.13), 0.26, 1.0, "team_dark"),
    Part((0.12, 0.26, 0.12), (0.20, 0.13, 0.13), 0.26, -1.0, "team_dark"),
    Part((0.12, 0.26, 0.12), (-0.20, 0.13, -0.13), 0.26, -1.0, "team_dark"),
    Part((0.12, 0.26, 0.12), (-0.20, 0.13, 0.13), 0.26, 1.0, "team_dark"),
    Part((0.62, 0.30, 0.36), (0.0, 0.40, 0.0), 0.0, 0.0, "team"),
    Part((0.50, 0.06, 0.26), (0.0, 0.26, 0.0), 0.0, 0.0, "light"),  # belly
    Part((0.36, 0.30, 0.32), (0.40, 0.66, 0.0), 0.0, 0.0, "team"),  # head
    Part((0.18, 0.14, 0.22), (0.64, 0.60, 0.0), 0.0, 0.0, "light"),  # snout
    Part((0.04, 0.04, 0.04), (0.735, 0.64, -0.05), 0.0, 0.0, "eyes"),  # nostrils
    Part((0.04, 0.04, 0.04), (0.735, 0.64, 0.05), 0.0, 0.0, "eyes"),
    Part((0.02, 0.07, 0.07), (0.585, 0.72, -0.09), 0.0, 0.0, "eyes"),
    Part((0.02, 0.07, 0.07), (0.585, 0.72, 0.09), 0.0, 0.0, "eyes"),
    Part((0.10, 0.20, 0.06), (0.32, 0.72, -0.19), 0.0, 0.0, "team_dark"),  # floppy ears
    Part((0.10, 0.20, 0.06), (0.32, 0.72, 0.19), 0.0, 0.0, "team_dark"),
    Part((0.22, 0.03, 0.16), (-0.02, 0.57, -0.25), 0.0, 0.0, "team_dark"),  # little wings
    Part((0.22, 0.03, 0.16), (-0.02, 0.57, 0.25), 0.0, 0.0, "team_dark"),
    Part((0.36, 0.10, 0.10), (-0.46, 0.46, 0.0), 0.0, 0.0, "team"),  # tail
    Part((0.10, 0.12, 0.12), (-0.66, 0.50, 0.0), 0.0, 0.0, "light"),  # tail tip
)

ROBOT = (  # Hooker: heavy steam robot with a hook arm
    Part((0.20, 0.44, 0.20), (0.0, 0.22, -0.13), 0.44, 1.0, "metal"),
    Part((0.20, 0.44, 0.20), (0.0, 0.22, 0.13), 0.44, -1.0, "metal"),
    Part((0.36, 0.50, 0.56), (0.0, 0.70, 0.0), 0.0, 0.0, "team"),
    Part((0.38, 0.10, 0.58), (0.0, 0.48, 0.0), 0.0, 0.0, "dark"),  # belt
    Part((0.26, 0.24, 0.30), (0.02, 1.07, 0.0), 0.0, 0.0, "metal"),  # head
    Part((0.02, 0.06, 0.22), (0.155, 1.09, 0.0), 0.0, 0.0, "glow"),  # visor
    Part((0.10, 0.26, 0.10), (-0.14, 1.12, 0.17), 0.0, 0.0, "dark"),  # chimney
    Part((0.16, 0.46, 0.16), (0.0, 0.66, -0.36), 0.88, -0.8, "metal"),  # left arm
    Part((0.22, 0.48, 0.22), (0.0, 0.64, 0.39), 0.88, 0.8, "team_dark"),  # hook arm
    Part((0.26, 0.08, 0.08), (0.08, 0.36, 0.39), 0.88, 0.8, "dark"),  # the hook
    Part((0.08, 0.16, 0.08), (0.19, 0.42, 0.39), 0.88, 0.8, "dark"),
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

MODELS: dict[str, tuple[Part, ...]] = {"yusuf": DRAKE, "hooker": ROBOT, "turret": TURRET}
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
    return 1.0 if part.color in ("glow", "team_glow") else 0.0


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


def pose(
    parts: tuple[Part, ...], x: float, z: float, facing: float, swing: float, y: float = 0.0
) -> list[glm.mat4]:
    """Model matrix of every part (for a unit cube centred on the origin).

    facing: radians on the ground plane (0 = +x, towards +z); swing: -1..1 walk phase;
    y: height of the ground under the unit.
    """
    base = glm.translate(glm.vec3(x, y, z))
    # Ground angle (towards +z) becomes a rotation about -y in world space.
    base = glm.rotate(base, -facing, glm.vec3(0.0, 1.0, 0.0))
    matrices: list[glm.mat4] = []
    for part in parts:
        m = base
        if part.swing:
            pivot = glm.vec3(0.0, part.pivot_y, 0.0)
            m = glm.translate(m, pivot)
            m = glm.rotate(m, swing * part.swing * MAX_SWING, glm.vec3(0.0, 0.0, 1.0))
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
