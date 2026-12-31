"""Map decorations built from coloured boxes: railings, lanterns, masts, banners...

Everything here is visual only and built once per map. Railings are automatic (along every
floor edge that drops into the void); the rest comes from the map's decor layer.
"""

import math
import random
from dataclasses import dataclass

from pyglm import glm

from moba_client.render.voxels import BlockWorld
from moba_shared.grid import Cell

type Color = tuple[float, float, float]

WOOD: Color = (0.55, 0.40, 0.26)
DARK_WOOD: Color = (0.32, 0.22, 0.15)
IRON: Color = (0.20, 0.20, 0.23)
STONE: Color = (0.56, 0.55, 0.53)
CLOTH: Color = (0.90, 0.86, 0.76)
GOLD: Color = (0.95, 0.75, 0.30)
LANTERN_GLOW: Color = (1.0, 0.70, 0.36)
FIRE: Color = (1.0, 0.50, 0.14)
SPARKLE: Color = (0.62, 0.86, 1.0)

LANTERN_LIGHT = ((2.6, 1.6, 0.75), 5.5)
"""Linear colour and radius of a lantern's light."""
BRAZIER_LIGHT = ((4.0, 2.0, 0.7), 8.0)
BRAZIER_GLOW = 0.5
"""Decor fire glows, but less than spells: effects should be the brightest thing on screen."""
SPARKLES = 320
RAIL_HEIGHTS = (0.42, 0.78)


@dataclass(frozen=True, slots=True)
class PropBox:
    matrix: glm.mat4
    """Places a unit cube centred on the origin."""
    color: Color
    emissive: float = 0.0


@dataclass(frozen=True, slots=True)
class Light:
    pos: tuple[float, float, float]
    color: Color
    """Linear, can exceed 1."""
    radius: float


@dataclass(slots=True)
class Props:
    boxes: list[PropBox]
    lights: list[Light]


def box(
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    color: Color,
    emissive: float = 0.0,
    yaw: float = 0.0,
    roll: float = 0.0,
    pitch: float = 0.0,
) -> PropBox:
    """A box; yaw turns it about the vertical axis, roll about z, pitch about x."""
    m = glm.translate(glm.vec3(*center))
    if yaw:
        m = glm.rotate(m, yaw, glm.vec3(0.0, 1.0, 0.0))
    if roll:
        m = glm.rotate(m, roll, glm.vec3(0.0, 0.0, 1.0))
    if pitch:
        m = glm.rotate(m, pitch, glm.vec3(1.0, 0.0, 0.0))
    return PropBox(glm.scale(m, glm.vec3(*size)), color, emissive)


def build_props(world: BlockWorld, team_colors: list[Color]) -> Props:
    props = Props([], [])
    _railings(world, props)
    grid, look = world.grid, world.look
    for z in range(grid.height):
        for x in range(grid.width):
            prop = look.prop(x, z)
            if prop in ".PRs":
                continue  # nothing, or built into the terrain
            column = world.column(x, z)
            base = column.top + 1 if column else 0.0
            cx, cz = x + 0.5, z + 0.5
            match prop:
                case "L":
                    _lantern(props, cx, base, cz)
                case "H":
                    _brazier(props, x + 1.0, base, z + 1.0)
                case "b":
                    _barrel(props, cx, base, cz)
                case "M":
                    _mast(props, cx, base, cz, _lengthwise(world, x, z))
                case "W":
                    _wheel(props, cx, base, cz, _lengthwise(world, x, z))
                case "S":
                    _bowsprit(props, x, base, cz)
                case digit if digit.isdigit():
                    _banner(props, cx, base, cz, team_colors[int(digit) % len(team_colors)])
                case _:
                    pass  # unknown decor: draw nothing rather than fail
    if not world.water:
        _sparkles(world, props)
    return props


def _lengthwise(world: BlockWorld, x: int, z: int) -> float:
    """Yaw that turns an x-facing prop along the ship it stands on: the longer way the
    deck runs through this cell."""
    grid = world.grid

    def run(dx: int, dz: int) -> int:
        n, nx, nz = 0, x + dx, z + dz
        while grid.in_bounds(nx, nz) and grid.cell(nx, nz) is not Cell.VOID:
            n, nx, nz = n + 1, nx + dx, nz + dz
        return n

    return 0.0 if run(1, 0) + run(-1, 0) >= run(0, 1) + run(0, -1) else math.pi / 2


def _railings(world: BlockWorld, props: Props) -> None:
    """A wooden fence along every walkable edge that drops into the void."""
    grid = world.grid
    posts: set[tuple[float, float, float]] = set()
    for z in range(grid.height):
        for x in range(grid.width):
            if grid.cell(x, z) not in (Cell.FLOOR, Cell.OBSTACLE):
                continue
            y = float(world.look.level(x, z))
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, nz = x + dx, z + dz
                if grid.in_bounds(nx, nz) and grid.cell(nx, nz) is not Cell.VOID:
                    continue
                # The edge between the two cells, pulled slightly onto this one.
                ex = x + 0.5 + dx * 0.44
                ez = z + 0.5 + dz * 0.44
                along_x = dx == 0
                for h in RAIL_HEIGHTS:
                    size = (1.0, 0.07, 0.06) if along_x else (0.06, 0.07, 1.0)
                    props.boxes.append(box((ex, y + h, ez), size, DARK_WOOD))
                for s in (-0.5, 0.5):
                    px, pz = (ex + s, ez) if along_x else (ex, ez + s)
                    posts.add((round(px, 2), y, round(pz, 2)))
    for px, y, pz in sorted(posts):
        props.boxes.append(box((px, y + 0.48, pz), (0.13, 0.96, 0.13), WOOD))


def _lantern(props: Props, x: float, y: float, z: float) -> None:
    props.boxes += [
        box((x, y + 0.6, z), (0.14, 1.2, 0.14), DARK_WOOD),
        box((x, y + 1.24, z), (0.34, 0.06, 0.34), IRON),
        box((x, y + 1.38, z), (0.24, 0.24, 0.24), LANTERN_GLOW, 1.0),
        box((x, y + 1.53, z), (0.32, 0.07, 0.32), IRON),
    ]
    color, radius = LANTERN_LIGHT
    props.lights.append(Light((x, y + 1.4, z), color, radius))


def _brazier(props: Props, x: float, y: float, z: float) -> None:
    """A fire bowl on a stone plinth, centred on the corner shared by a 2x2 block."""
    props.boxes += [
        box((x, y + 0.25, z), (1.7, 0.5, 1.7), STONE),
        box((x, y + 0.6, z), (1.1, 0.2, 1.1), STONE),
        box((x, y + 0.95, z), (1.0, 0.5, 1.0), IRON),
        box((x, y + 1.2, z), (0.8, 0.06, 0.8), (0.35, 0.12, 0.05), 0.3),  # embers
    ]
    for dx, dz, h, size, color in (
        (0.0, 0.0, 1.45, 0.42, FIRE),
        (0.2, -0.15, 1.35, 0.26, FIRE),
        (-0.18, 0.16, 1.32, 0.22, FIRE),
        (-0.05, -0.05, 1.78, 0.22, (1.0, 0.78, 0.30)),
        (0.08, 0.1, 2.02, 0.12, (1.0, 0.90, 0.55)),
    ):
        props.boxes.append(
            box((x + dx, y + h, z + dz), (size, size, size), color, BRAZIER_GLOW, yaw=h)
        )
    color, radius = BRAZIER_LIGHT
    props.lights.append(Light((x, y + 1.6, z), color, radius))


def _barrel(props: Props, x: float, y: float, z: float) -> None:
    for yaw in (0.0, math.pi / 4):  # two crossed boxes read as a round barrel
        props.boxes.append(box((x, y + 0.38, z), (0.56, 0.76, 0.56), WOOD, yaw=yaw))
        for h in (0.14, 0.62):
            props.boxes.append(box((x, y + h, z), (0.6, 0.07, 0.6), IRON, yaw=yaw))
    props.boxes.append(box((x, y + 0.77, z), (0.5, 0.03, 0.5), DARK_WOOD))


def _turned(x: float, z: float, yaw: float, dx: float, dz: float) -> tuple[float, float]:
    """(x, z) moved by an offset given for a prop facing +x, turned by yaw."""
    c, s = math.cos(yaw), math.sin(yaw)
    return x + dx * c + dz * s, z - dx * s + dz * c


def _mast(props: Props, x: float, y: float, z: float, yaw: float = 0.0) -> None:
    """A mast with its sails furled on the yards across the ship (it is docked)."""
    height = 6.5  # any taller and it hides too much of the deck behind it
    props.boxes.append(box((x, y + height / 2, z), (0.34, height, 0.34), WOOD))
    for h, span in ((2.2, 5.6), (4.0, 4.4), (5.6, 3.2)):
        props.boxes.append(box((x, y + h, z), (0.18, 0.18, span), DARK_WOOD, yaw=yaw))
        sx, sz = _turned(x, z, yaw, 0.12, 0.0)
        props.boxes.append(box((sx, y + h - 0.2, sz), (0.34, 0.3, span - 0.5), CLOTH, yaw=yaw))
    props.boxes.append(box((x, y + height - 0.6, z), (1.1, 0.25, 1.1), DARK_WOOD))
    fx, fz = _turned(x, z, yaw, 0.0, -0.4)
    flag = (0.04, 0.4, 0.8)
    props.boxes.append(box((fx, y + height + 0.35, fz), flag, (0.8, 0.2, 0.2), yaw=yaw))


def _wheel(props: Props, x: float, y: float, z: float, yaw: float = 0.0) -> None:
    props.boxes.append(box((x, y + 0.45, z), (0.16, 0.9, 0.16), DARK_WOOD))
    sx, sz = _turned(x, z, yaw, -0.12, 0.0)
    for i in range(4):  # spokes, in the plane facing the stern
        props.boxes.append(
            box((sx, y + 0.95, sz), (0.05, 0.9, 0.07), WOOD, yaw=yaw, pitch=i * math.pi / 4)
        )
    hx, hz = _turned(x, z, yaw, -0.14, 0.0)
    props.boxes.append(box((hx, y + 0.95, hz), (0.08, 0.2, 0.2), GOLD, yaw=yaw))


def _bowsprit(props: Props, x: int, y: float, z: float) -> None:
    props.boxes.append(box((x + 1.6, y + 0.7, z), (3.2, 0.24, 0.24), WOOD, roll=0.3))
    props.boxes.append(box((x + 0.2, y + 0.3, z), (0.6, 0.6, 0.5), DARK_WOOD))


def _banner(props: Props, x: float, y: float, z: float, color: Color) -> None:
    props.boxes += [
        box((x, y + 1.4, z), (0.1, 2.8, 0.1), DARK_WOOD),
        box((x, y + 2.86, z), (0.16, 0.16, 0.16), GOLD),
        box((x, y + 2.62, z), (0.07, 0.07, 0.8), DARK_WOOD),
        box((x, y + 2.0, z), (0.05, 1.2, 0.72), color),
        box((x, y + 1.36, z), (0.05, 0.12, 0.72), GOLD),
    ]


def _sparkles(world: BlockWorld, props: Props) -> None:
    """Specks of light drifting in the abyss below the map."""
    rng = random.Random(7)
    w, h = world.grid.width, world.grid.height
    for _ in range(SPARKLES):
        x, z = rng.uniform(-12, w + 12), rng.uniform(-12, h + 12)
        y = rng.uniform(-24.0, -1.5)
        if world.column(math.floor(x), math.floor(z)) is not None:
            continue  # would be inside the island or a spire
        size = rng.uniform(0.05, 0.13)
        props.boxes.append(box((x, y, z), (size, size, size), SPARKLE, rng.uniform(0.5, 1.0)))
