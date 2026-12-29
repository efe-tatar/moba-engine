"""Draws the world with moderngl: terrain, units, projectiles, ground decals, UI rects."""

import math
import struct
from dataclasses import dataclass
from importlib.resources import files

import moderngl
import numpy as np
from pyglm import glm

from moba_client.interpolation import ProjectileView, UnitView
from moba_client.render.camera import Camera
from moba_client.render.hero_model import (
    MAX_PARTS,
    WalkAnimator,
    model_for,
    part_color,
    part_emissive,
    pose,
)
from moba_client.render.textures import build_atlas
from moba_client.render.voxels import FACES, build_terrain
from moba_shared.effects import Visual
from moba_shared.geometry import Vec2
from moba_shared.grid import Grid
from moba_shared.protocol import UNIT_STUNNED

FOG_COLOR = (0.52, 0.57, 0.64)
SUN_DIR = glm.normalize(glm.vec3(0.45, 1.0, 0.3))
SUN_COLOR = (1.0, 0.86, 0.68)
AMBIENT = (0.46, 0.50, 0.62)
TEAM_COLORS = (
    (0.86, 0.20, 0.24), (0.24, 0.66, 0.30), (0.26, 0.40, 0.85), (0.95, 0.55, 0.20),
    (0.58, 0.24, 0.72), (0.26, 0.78, 0.90), (0.92, 0.30, 0.86),
)  # fmt: skip
MAX_INSTANCES = 64 * MAX_PARTS + 256
INSTANCE_FLOATS = 20  # mat4 + rgba (a = emissive)
MAX_RECTS = 512
PROJECTILE_LOOKS: dict[int, tuple[float, tuple[float, float, float]]] = {
    Visual.FIREBALL: (0.20, (1.0, 0.55, 0.15)),
    Visual.FIRE_SPIT: (0.32, (1.0, 0.78, 0.25)),
    Visual.HOOK: (0.30, (0.55, 0.57, 0.62)),
}
CHAIN_LINK_SPACING = 0.3
STUN_STARS = 3
STUN_HEIGHT = 1.5
"""Visual -> (cube size, colour) for projectiles."""

type RGBA = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Decal:
    x: float
    z: float
    radius: float
    color: tuple[float, float, float]
    alpha: float
    thickness: float = 0.18
    fill: float = 0.0
    direction: float = 0.0
    half_angle: float = math.pi


@dataclass(frozen=True, slots=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    color: RGBA


def team_color(team: int) -> tuple[float, float, float]:
    return TEAM_COLORS[team % len(TEAM_COLORS)]


def _shader(name: str) -> str:
    source = (files("moba_client") / "shaders" / name).read_text(encoding="utf-8")
    include = '#include "lighting.glsl"'
    if include in source:
        lighting = (files("moba_client") / "shaders" / "lighting.glsl").read_text(encoding="utf-8")
        source = source.replace(include, lighting)
    return source


def _cube_vertices() -> bytes:
    """Unit cube centred on the origin: position + normal, 36 vertices."""
    data: list[float] = []
    for normal, corners in FACES:
        for i in (0, 1, 2, 0, 2, 3):
            cx, cy, cz = corners[i]
            data += (cx - 0.5, cy - 0.5, cz - 0.5, *normal)
    return np.array(data, dtype=np.float32).tobytes()


class Renderer:
    def __init__(self, ctx: moderngl.Context) -> None:
        self.ctx = ctx
        self.walk = WalkAnimator()
        self.hero_ids: tuple[str, ...] = ()
        """GameData.hero_ids, to turn UnitView.hero indexes into model names."""
        self._time = 0.0
        self._terrain_prog = self._program("terrain")
        self._unit_prog = self._program("unit")
        self._decal_prog = self._program("decal")
        self._ui_prog = self._program("ui")

        atlas = build_atlas()[::-1].copy()  # OpenGL textures start at the bottom row
        self._atlas = ctx.texture((atlas.shape[1], atlas.shape[0]), 4, atlas.tobytes())
        self._atlas.filter = (moderngl.NEAREST, moderngl.NEAREST)  # crisp pixel art
        self._atlas.repeat_x = self._atlas.repeat_y = False

        self._terrain_vao: moderngl.VertexArray | None = None
        cube = ctx.buffer(_cube_vertices())
        self._instances = ctx.buffer(reserve=MAX_INSTANCES * INSTANCE_FLOATS * 4, dynamic=True)
        self._unit_vao = _vertex_array(
            ctx,
            self._unit_prog,
            [
                (cube, "3f 3f", "in_pos", "in_normal"),
                (self._instances, "16f 4f/i", "i_model", "i_color"),
            ],
        )
        quad = ctx.buffer(np.array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1], "f4").tobytes())
        self._decal_vao = _vertex_array(ctx, self._decal_prog, [(quad, "2f", "in_quad")])
        corners = ctx.buffer(np.array([0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1], "f4").tobytes())
        self._rects = ctx.buffer(reserve=MAX_RECTS * 8 * 4, dynamic=True)
        self._ui_vao = _vertex_array(
            ctx,
            self._ui_prog,
            [(corners, "2f", "in_corner"), (self._rects, "4f 4f/i", "i_rect", "i_color")],
        )

    def set_map(self, grid: Grid) -> None:
        vertices = self.ctx.buffer(build_terrain(grid).tobytes())
        self._terrain_vao = _vertex_array(
            self.ctx,
            self._terrain_prog,
            [(vertices, "3f 2f 3f 1f", "in_pos", "in_uv", "in_normal", "in_ao")],
        )

    def draw(
        self,
        camera: Camera,
        units: list[UnitView],
        projectiles: list[ProjectileView],
        decals: list[Decal],
        dt: float,
    ) -> None:
        self._time += dt
        ctx = self.ctx
        ctx.clear(*FOG_COLOR)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        view_proj = camera.view_proj().to_bytes()
        eye = camera.eye().to_bytes()
        for prog in (self._terrain_prog, self._unit_prog):
            _write(prog, "u_view_proj", view_proj)
            _write(prog, "u_eye", eye)
            _write(prog, "u_sun_dir", SUN_DIR.to_bytes())
            _write(prog, "u_sun_color", struct.pack("3f", *SUN_COLOR))
            _write(prog, "u_ambient", struct.pack("3f", *AMBIENT))
            _write(prog, "u_fog_color", struct.pack("3f", *FOG_COLOR))

        if self._terrain_vao is not None:
            self._atlas.use(0)
            _write(self._terrain_prog, "u_atlas", struct.pack("i", 0))
            self._terrain_vao.render()

        self._draw_instances(units, projectiles, dt)

        ctx.disable(moderngl.CULL_FACE)  # decal quads are flat; draw both sides
        ctx.enable(moderngl.BLEND)
        ctx.fbo.depth_mask = False
        _write(self._decal_prog, "u_view_proj", view_proj)
        for d in decals:
            prog = self._decal_prog
            _write(prog, "u_center", struct.pack("2f", d.x, d.z))
            _write(prog, "u_radius", struct.pack("f", d.radius))
            _write(prog, "u_color", struct.pack("3f", *d.color))
            _write(prog, "u_alpha", struct.pack("f", d.alpha))
            _write(prog, "u_thickness", struct.pack("f", d.thickness))
            _write(prog, "u_fill", struct.pack("f", d.fill))
            _write(prog, "u_direction", struct.pack("f", d.direction))
            _write(prog, "u_half_angle", struct.pack("f", d.half_angle))
            self._decal_vao.render()
        ctx.fbo.depth_mask = True
        ctx.disable(moderngl.BLEND)

    def draw_ui(self, rects: list[Rect], width: int, height: int) -> None:
        """Flat rectangles over everything, in window pixels."""
        if not rects:
            return
        ctx = self.ctx
        ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        ctx.enable(moderngl.BLEND)
        data = bytearray()
        for r in rects[:MAX_RECTS]:
            data += struct.pack("8f", r.x, r.y, r.w, r.h, *r.color)
        self._rects.write(bytes(data))
        _write(self._ui_prog, "u_screen", struct.pack("2f", width, height))
        self._ui_vao.render(instances=min(len(rects), MAX_RECTS))
        ctx.disable(moderngl.BLEND)

    def _draw_instances(
        self, units: list[UnitView], projectiles: list[ProjectileView], dt: float
    ) -> None:
        self.walk.forget_except({u.id for u in units})
        data = bytearray()
        count = 0
        for u in units:
            if u.dead:
                continue
            hero = self.hero_ids[u.hero - 1] if 0 < u.hero <= len(self.hero_ids) else None
            parts = model_for(hero)
            if count + len(parts) > MAX_INSTANCES:
                break
            swing = self.walk.update(u.id, u.pos.x, u.pos.y, dt)
            color = team_color(u.team)
            for part, matrix in zip(
                parts, pose(parts, u.pos.x, u.pos.y, u.facing, swing), strict=True
            ):
                data += matrix.to_bytes()
                data += struct.pack("4f", *part_color(part, color), part_emissive(part))
                count += 1
            if u.flags & UNIT_STUNNED:
                count += self._stun_stars(data, u)
        positions = {u.id: u.pos for u in units if not u.dead}
        for p in projectiles:
            if count >= MAX_INSTANCES - 64:
                break
            if p.visual == Visual.HOOK and p.owner in positions:
                count += self._chain(data, positions[p.owner], p.pos)
            size, color = PROJECTILE_LOOKS.get(p.visual, (0.2, (1.0, 1.0, 1.0)))
            if p.visual == Visual.HOOK:  # a hook does not spin: it points where it flies
                m = glm.translate(glm.vec3(p.pos.x, 0.6, p.pos.y))
                data += glm.scale(m, glm.vec3(size, size * 0.5, size)).to_bytes()
                data += struct.pack("4f", *color, 0.0)
                count += 1
                continue
            spin = self._time * 9.0 + p.id
            m = glm.translate(glm.vec3(p.pos.x, 0.6, p.pos.y))
            m = glm.rotate(m, spin, glm.normalize(glm.vec3(1.0, 1.0, 0.3)))
            data += glm.scale(m, glm.vec3(size)).to_bytes()
            data += struct.pack("4f", *color, 1.0)
            count += 1
        if count:
            self._instances.write(bytes(data))
            self._unit_vao.render(instances=count)

    def _chain(self, data: bytearray, start: Vec2, end: Vec2) -> int:
        """Small links from the thrower to its hook."""
        length = start.distance_to(end)
        links = min(48, int(length / CHAIN_LINK_SPACING))
        for i in range(1, links):
            p = start + (end - start) * (i / links)
            m = glm.translate(glm.vec3(p.x, 0.6, p.y))
            data += glm.scale(m, glm.vec3(0.08)).to_bytes()
            data += struct.pack("4f", 0.35, 0.36, 0.40, 0.0)
        return max(0, links - 1)

    def _stun_stars(self, data: bytearray, u: UnitView) -> int:
        for i in range(STUN_STARS):
            angle = self._time * 4.0 + i * math.tau / STUN_STARS
            x, z = u.pos.x + math.cos(angle) * 0.3, u.pos.y + math.sin(angle) * 0.3
            m = glm.translate(glm.vec3(x, STUN_HEIGHT, z))
            m = glm.rotate(m, self._time * 6.0, glm.vec3(0.0, 1.0, 0.0))
            data += glm.scale(m, glm.vec3(0.11)).to_bytes()
            data += struct.pack("4f", 1.0, 0.9, 0.3, 1.0)
        return STUN_STARS

    def _program(self, name: str) -> moderngl.Program:
        return self.ctx.program(
            vertex_shader=_shader(f"{name}.vert"), fragment_shader=_shader(f"{name}.frag")
        )


def _write(prog: moderngl.Program, name: str, data: bytes) -> None:
    """Set a uniform; uniforms the shader compiler optimised away are skipped."""
    try:
        uniform = prog[name]
    except KeyError:
        return
    if isinstance(uniform, moderngl.Uniform):
        uniform.write(data)


type VertexSpec = tuple[moderngl.Buffer, str, *tuple[str, ...]]


def _vertex_array(
    ctx: moderngl.Context, prog: moderngl.Program, specs: list[VertexSpec]
) -> moderngl.VertexArray:
    """Typed wrapper: moderngl's own signature is untyped (*args)."""
    return ctx.vertex_array(prog, specs)  # pyright: ignore[reportUnknownMemberType]
