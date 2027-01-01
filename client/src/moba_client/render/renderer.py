"""Draws the world with moderngl: terrain, props, units, projectiles, ground decals, UI rects."""

import math
import struct
from dataclasses import dataclass
from importlib.resources import files

import moderngl
import numpy as np
from pyglm import glm

from moba_client.interpolation import ProjectileView, UnitView
from moba_client.render.animation import AnimState, UnitAnimator
from moba_client.render.camera import Camera
from moba_client.render.hero_model import (
    ANCHOR,
    FIXED_COLORS,
    MAX_PARTS,
    WRECKS,
    Frame,
    Part,
    WalkAnimator,
    model_for,
    part_color,
    part_emissive,
    pose,
    pose_frame,
)
from moba_client.render.postfx import PostFX
from moba_client.render.props import Light, Props, build_props
from moba_client.render.rig import Rig, front_point, highest_point, pose_rig, rig_for
from moba_client.render.rig_animation import RigAnimator, idle
from moba_client.render.shadows import ShadowMap
from moba_client.render.skins import TEXELS_PER_UNIT, build_skins, tile_index
from moba_client.render.textures import build_atlas
from moba_client.render.ui_atlas import UV, UiAtlas
from moba_client.render.voxels import FACES, WATER_Y, BlockWorld, build_terrain
from moba_client.render.water import SEA_MARGIN, SHORE_TEXELS, shore_distances
from moba_shared.effects import Visual
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData
from moba_shared.protocol import UNIT_STUNNED

# Lighting values are linear (HDR); colours written as sRGB are converted with _linear().
FOG_COLOR = (0.42, 0.50, 0.66)
"""sRGB colour of the pale mist just below the floor."""
VOID_COLOR = (0.08, 0.12, 0.26)
"""sRGB colour of the abyss far below (and the background)."""
SEA_HAZE = (0.50, 0.70, 0.78)
SEA_DEEP = (0.12, 0.34, 0.46)
"""On water maps, the mist and the far colour (FOG_COLOR and VOID_COLOR on sky maps)."""
SUN_DIR = glm.normalize(glm.vec3(0.55, 1.0, 0.35))
SUN_COLOR = (1.55, 1.25, 0.92)
AMBIENT = (0.20, 0.24, 0.36)
EMISSIVE_BOOST = 4.0
"""Glowing parts are this bright, so they bloom."""
TEAM_COLORS = (
    (0.26, 0.45, 0.90), (0.86, 0.22, 0.24), (0.24, 0.66, 0.30), (0.95, 0.55, 0.20),
    (0.58, 0.24, 0.72), (0.26, 0.78, 0.90), (0.92, 0.30, 0.86),
)  # fmt: skip
MAX_INSTANCES = 64 * MAX_PARTS + 256
INSTANCE_FLOATS = 22  # mat4 + rgba (a = emissive) + skin tiles (all faces, front)
MAX_RECTS = 2048
RECT_FLOATS = 13  # rect, uv, rgba, sweep
PORTRAIT_SIZE = 128
PORTRAIT_SPOT = glm.vec3(-500.0, 0.0, -500.0)
"""Portraits are posed far from the map: outside the shadow map, away from lamps."""
MAX_LIGHTS = 32
"""Must match lighting.glsl."""
PROJECTILE_HEIGHT = 0.6
PROJECTILE_LOOKS: dict[int, tuple[float, tuple[float, float, float]]] = {
    Visual.FIREBALL: (0.20, (1.0, 0.55, 0.15)),
    Visual.FIRE_SPIT: (0.32, (1.0, 0.78, 0.25)),
    Visual.HOOK: (0.30, (0.55, 0.57, 0.62)),
    Visual.TURRET_BOLT: (0.30, (0.75, 0.90, 1.0)),
    Visual.ORB_BOLT: (0.20, (0.85, 0.50, 1.0)),
}
"""Visual -> (cube size, colour) for projectiles."""
TURRET_SHOT_HEIGHT = 2.4
"""Turret bolts start at the crystal and drop to hit height on the way."""
CHAIN_LINK_SPACING = 0.16
STUN_STARS = 3
STUN_HEIGHT = 1.5
HEIGHT_FOLLOW = 14.0
"""How fast a unit's drawn height catches up with the ground under it (per second)."""
ORB_COLOR = (0.80, 0.45, 1.0)
ORB_HEIGHT = 1.05
"""A hero's orb floats this high, bobbing a little."""
ORB_ORBIT = 0.6
"""Radius of the circle an orb draws around the unit holding it."""
ORB_LIGHT = ((1.6, 0.8, 2.4), 3.5)
POWERUP_HEIGHT = 0.75
"""Power-up gems float this high, bobbing a little."""
POWERUP_LIGHT = 1.2
"""How bright a power-up lights the ground around it (times its colour)."""
ORB_VISUALS = frozenset({Visual.ORB, Visual.ORB_HELD})
CRYSTAL_LIGHT = 3.2
"""Strength of the light a structure's team crystal casts."""
OUTLINE_WIDTH = 0.05
"""Width (world units) of the rim around the unit under the cursor."""
FLASH_EMISSIVE = 0.35
"""How much a unit that was just hit glows, at the start of its flash."""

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
    intensity: float = 1.0
    """Above 1 the decal glows (bloom)."""


@dataclass(frozen=True, slots=True)
class Rect:
    """A screen quad: plain colour, or a piece of the UI atlas, or a portrait, tinted."""

    x: float
    y: float
    w: float
    h: float
    color: RGBA
    uv: UV | None = None
    """None: a plain rectangle."""
    texture: int = 0
    """0 = the UI atlas; other values are portrait handles from Renderer.portrait()."""
    sweep: float = 0.0
    """Above 0: only this last fraction of a clockwise turn from the top is drawn."""


def _linear(c: tuple[float, float, float]) -> tuple[float, float, float]:
    return (c[0] ** 2.2, c[1] ** 2.2, c[2] ** 2.2)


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
            data += (cx - 0.5, cy - 0.5, cz - 0.5, *normal, *_CUBE_UVS[i])
    return np.array(data, dtype=np.float32).tobytes()


_CUBE_UVS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
"""Texture corners of each face, in the order voxels.FACES lists its corners."""
_PLAIN = struct.pack("2f", -1.0, -1.0)
"""Skin tiles of a box with none (a plain colour)."""


CHAIN_SKIN = struct.pack("2f", tile_index("iron"), -1.0)


def _skins(part: Part) -> bytes:
    return struct.pack("2f", tile_index(part.texture), tile_index(part.front))


def _pixel_texture(ctx: moderngl.Context, image: np.ndarray) -> moderngl.Texture:
    """A crisp pixel-art texture (image row 0 at the top)."""
    flipped = image[::-1].copy()  # OpenGL textures start at the bottom row
    texture = ctx.texture((flipped.shape[1], flipped.shape[0]), 4, flipped.tobytes())
    texture.filter = (moderngl.NEAREST, moderngl.NEAREST)
    texture.repeat_x = texture.repeat_y = False
    return texture


class Renderer:
    _fog = FOG_COLOR
    _void = VOID_COLOR
    """The mist and far colours of the current map (sky or sea)."""

    use_rigs = True
    """False: heroes with a rig show their old box model instead (the inspector)."""

    def __init__(self, ctx: moderngl.Context) -> None:
        self.ctx = ctx
        self.walk, self.animator, self.rig_animator = WalkAnimator(), UnitAnimator(), RigAnimator()
        self.unit_kinds: tuple[str, ...] = ()
        """GameData.unit_kinds, to turn UnitView.kind indexes into model names."""
        self.structure_kinds: frozenset[str] = frozenset()
        """Kinds that are structures: they do not turn, and leave a wreck when destroyed."""
        self.world: BlockWorld | None = None
        self.highlight: tuple[int, tuple[float, float, float]] | None = None
        """(unit id, sRGB colour): the unit under the cursor, drawn with a rim of that colour."""
        self.flash: dict[int, float] = {}
        self.powerups: list[tuple[Vec2, tuple[float, float, float]]] = []
        """Power-ups that are up, with their colour: set by the game every frame."""
        """Unit id -> 0..1: how white it is drawn (just took a hit)."""
        self.frames: dict[int, Frame] = {}
        # Units drawn with these parts and matrices instead of their own model (the
        # inspector's jointed rigs).
        self.posed: dict[int, tuple[tuple[Part, ...], list[glm.mat4]]] = {}
        """Unit id -> an animation frame drawn instead of its walk (render/animation.py)."""
        self._time = 0.0
        self._heights: dict[int, float] = {}
        self._terrain_prog = self._program("terrain")
        self._unit_prog = self._program("unit")
        self._outline_prog = self._program("outline")
        self._decal_prog = self._program("decal")
        self._ui_prog = self._program("ui")
        self._shadow_terrain_prog = self._program("shadow_terrain", "shadow")
        self._shadow_unit_prog = self._program("shadow_unit", "shadow")
        self._water_prog = self._program("water")
        self._water_vao: moderngl.VertexArray | None = None
        self._shore: moderngl.Texture | None = None
        self.shadows = ShadowMap(ctx)
        self.post = PostFX(ctx, _shader)

        self._atlas, self._skins = (
            _pixel_texture(ctx, build_atlas()),
            _pixel_texture(ctx, build_skins()),
        )

        self._terrain_vao: moderngl.VertexArray | None = None
        self._terrain_shadow_vao: moderngl.VertexArray | None = None
        self._cube = ctx.buffer(_cube_vertices())
        self._instances = ctx.buffer(reserve=MAX_INSTANCES * INSTANCE_FLOATS * 4, dynamic=True)
        self._unit_vao, self._unit_shadow_vao = self._box_vaos(self._instances)
        self._instance_count = 0
        self._outlines = ctx.buffer(reserve=MAX_INSTANCES * INSTANCE_FLOATS * 4, dynamic=True)
        self._outline_vao = _vertex_array(
            ctx,
            self._outline_prog,
            [
                (self._cube, "3f 20x", "in_pos"),
                (self._outlines, "16f 4f/i", "i_model", "i_color"),
            ],
        )
        self._outline_count = 0
        self._props_vao: moderngl.VertexArray | None = None
        self._props_shadow_vao: moderngl.VertexArray | None = None
        self._props = Props([], [])
        quad = ctx.buffer(np.array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1], "f4").tobytes())
        self._decal_vao = _vertex_array(ctx, self._decal_prog, [(quad, "2f", "in_quad")])
        self._rects, self._ui_vao = self._ui_quads()
        self._ui_atlas: moderngl.Texture | None = None
        self._white: UV = (0.0, 0.0, 0.0, 0.0)
        self._portraits: dict[int, tuple[moderngl.Texture, moderngl.Framebuffer]] = {}
        self._portrait_keys: dict[tuple[str | None, int, bool], int] = {}

    def _use_skins(self) -> None:
        self._skins.use(3)
        _write(self._unit_prog, "u_skins", struct.pack("i", 3))
        _write(self._unit_prog, "u_texels_per_unit", struct.pack("f", TEXELS_PER_UNIT))

    def _ui_quads(self) -> tuple[moderngl.Buffer, moderngl.VertexArray]:
        """The instance buffer of UI rectangles and the VAO that draws them."""
        ctx = self.ctx
        corners = ctx.buffer(np.array([0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1], "f4").tobytes())
        rects = ctx.buffer(reserve=MAX_RECTS * RECT_FLOATS * 4, dynamic=True)
        vao = _vertex_array(
            ctx,
            self._ui_prog,
            [
                (corners, "2f", "in_corner"),
                (rects, "4f 4f 4f 1f/i", "i_rect", "i_uv", "i_color", "i_sweep"),
            ],
        )
        return rects, vao

    def _box_vaos(
        self, instances: moderngl.Buffer
    ) -> tuple[moderngl.VertexArray, moderngl.VertexArray]:
        """Instanced boxes: one VAO to draw them lit, one for the shadow map."""
        lit = _vertex_array(
            self.ctx,
            self._unit_prog,
            [
                (self._cube, "3f 3f 2f", "in_pos", "in_normal", "in_uv"),
                (instances, "16f 4f 2f/i", "i_model", "i_color", "i_tiles"),
            ],
        )
        shadow = _vertex_array(
            self.ctx,
            self._shadow_unit_prog,
            [(self._cube, "3f 20x", "in_pos"), (instances, "16f 24x/i", "i_model")],
        )
        return lit, shadow

    def set_map(self, map_data: MapData) -> None:
        """Build the scenery for a map (again, when a new game starts)."""
        for old in (
            self._terrain_vao,
            self._terrain_shadow_vao,
            self._props_vao,
            self._props_shadow_vao,
            self._water_vao,
            self._shore,
        ):
            if old is not None:
                old.release()
        self._props_vao = self._props_shadow_vao = self._water_vao = self._shore = None
        self._heights = {}
        self.world = BlockWorld(map_data)
        self._fog, self._void = FOG_COLOR, VOID_COLOR
        if self.world.water:
            self._fog, self._void = SEA_HAZE, SEA_DEEP
            self._set_sea(map_data)
        vertices = self.ctx.buffer(build_terrain(map_data).tobytes())
        self._terrain_vao = _vertex_array(
            self.ctx,
            self._terrain_prog,
            [(vertices, "3f 2f 3f 1f", "in_pos", "in_uv", "in_normal", "in_ao")],
        )
        self._terrain_shadow_vao = _vertex_array(
            self.ctx, self._shadow_terrain_prog, [(vertices, "3f 24x", "in_pos")]
        )
        self._props = build_props(self.world, list(TEAM_COLORS))
        data = bytearray()
        for b in self._props.boxes:
            data += b.matrix.to_bytes() + struct.pack("4f", *b.color, b.emissive) + _PLAIN
        if data:
            buffer = self.ctx.buffer(bytes(data))
            self._props_vao, self._props_shadow_vao = self._box_vaos(buffer)
        self.shadows.fit(map_data.grid.width, map_data.grid.height, SUN_DIR)

    def _set_sea(self, map_data: MapData) -> None:
        """The water plane, and the texture that tells it where to foam."""
        assert self.world is not None
        w, h = map_data.grid.width, map_data.grid.height
        shore = shore_distances(self.world)
        self._shore = self.ctx.texture(
            (w * SHORE_TEXELS, h * SHORE_TEXELS), 1, shore.tobytes(), dtype="f4"
        )
        self._shore.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self._shore.repeat_x = self._shore.repeat_y = False
        x0, z0, x1, z1 = -SEA_MARGIN, -SEA_MARGIN, w + SEA_MARGIN, h + SEA_MARGIN
        quad = np.array([x0, z0, x1, z1, x1, z0, x0, z0, x0, z1, x1, z1], "f4")  # faces up
        self._water_vao = _vertex_array(
            self.ctx, self._water_prog, [(self.ctx.buffer(quad.tobytes()), "2f", "in_pos")]
        )
        _write(self._water_prog, "u_map_size", struct.pack("2f", w, h))
        _write(self._water_prog, "u_water_y", struct.pack("f", WATER_Y))

    def ground_height(self, x: float, z: float) -> float:
        return self.world.surface(x, z) if self.world else 0.0

    def unit_height(self, unit_id: int, pos: Vec2) -> float:
        """Height a unit is drawn at (eased, so steps and slopes do not snap)."""
        return self._heights.get(unit_id, self.ground_height(pos.x, pos.y))

    def draw(
        self,
        camera: Camera,
        units: list[UnitView],
        projectiles: list[ProjectileView],
        decals: list[Decal],
        dt: float,
        target: moderngl.Framebuffer | None = None,
    ) -> None:
        """Draw the world into `target` (default: the window)."""
        self._time += dt
        target = target or self.ctx.screen
        self.post.resize(*target.size)
        assert self.post.scene is not None
        self._follow_ground(units, dt)
        self._fill_instances(units, projectiles, dt)

        self._shadow_pass()
        self._scene_pass(camera, self._lights(units, projectiles))
        self._decal_pass(camera, decals)
        self.post.finish(target)  # bloom, tone mapping, grading -> target

    def _follow_ground(self, units: list[UnitView], dt: float) -> None:
        ease = min(1.0, dt * HEIGHT_FOLLOW)
        heights: dict[int, float] = {}
        for u in units:
            ground = self.ground_height(u.pos.x, u.pos.y)
            old = self._heights.get(u.id, ground)
            heights[u.id] = old + (ground - old) * ease
        self._heights = heights

    def _lights(self, units: list[UnitView], projectiles: list[ProjectileView]) -> list[Light]:
        lights = list(self._props.lights)
        for p in projectiles:
            if p.visual in ORB_VISUALS:
                x, y, z = self._orb_spot(p, units)
                lights.append(Light((x, y, z), *ORB_LIGHT))
        for pos, color in self.powerups:
            glow = (color[0] * POWERUP_LIGHT, color[1] * POWERUP_LIGHT, color[2] * POWERUP_LIGHT)
            lights.append(Light(self._powerup_spot(pos), glow, 3.0))
        for u in units:
            if not u.dead and self._kind(u) in self.structure_kinds:
                c = team_color(u.team)
                color = (c[0] * CRYSTAL_LIGHT, c[1] * CRYSTAL_LIGHT, c[2] * CRYSTAL_LIGHT)
                y = self.unit_height(u.id, u.pos) + TURRET_SHOT_HEIGHT
                lights.append(Light((u.pos.x, y, u.pos.y), color, 5.0))
        return lights[:MAX_LIGHTS]

    def _shadow_pass(self) -> None:
        """Depth of everything as seen from the sun."""
        ctx = self.ctx
        light_vp = self.shadows.view_proj.to_bytes()
        self.shadows.fbo.use()
        self.shadows.fbo.clear(depth=1.0)
        ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.CULL_FACE)
        _write(self._shadow_terrain_prog, "u_light_view_proj", light_vp)
        _write(self._shadow_unit_prog, "u_light_view_proj", light_vp)
        if self._terrain_shadow_vao is not None:
            self._terrain_shadow_vao.render()
        if self._props_shadow_vao is not None:
            self._props_shadow_vao.render(instances=len(self._props.boxes))
        if self._instance_count:
            self._unit_shadow_vao.render(instances=self._instance_count)

    def _scene_pass(self, camera: Camera, lights: list[Light]) -> None:
        """Terrain, props and units, lit and shadowed, into the HDR target."""
        ctx = self.ctx
        scene = self.post.scene
        assert scene is not None
        light_vp = self.shadows.view_proj.to_bytes()
        scene.use()
        scene.clear(*_linear(self._void), 1.0)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        view_proj = camera.view_proj().to_bytes()
        eye = camera.eye().to_bytes()
        positions = bytearray()
        colors = bytearray()
        for light in lights:
            positions += struct.pack("4f", *light.pos, light.radius)
            colors += struct.pack("3f", *light.color)
        positions += bytes(16 * (MAX_LIGHTS - len(lights)))
        colors += bytes(12 * (MAX_LIGHTS - len(lights)))
        self.shadows.texture.use(1)
        for prog in (self._terrain_prog, self._unit_prog, self._water_prog):
            _write(prog, "u_view_proj", view_proj)
            _write(prog, "u_eye", eye)
            _write(prog, "u_sun_dir", SUN_DIR.to_bytes())
            _write(prog, "u_sun_color", struct.pack("3f", *SUN_COLOR))
            _write(prog, "u_ambient", struct.pack("3f", *AMBIENT))
            _write(prog, "u_fog_color", struct.pack("3f", *_linear(self._fog)))
            _write(prog, "u_void_color", struct.pack("3f", *_linear(self._void)))
            _write(prog, "u_shadow_map", struct.pack("i", 1))
            _write(prog, "u_light_view_proj", light_vp)
            _write(prog, "u_shadow_texel", struct.pack("f", self.shadows.texel))
            _write(prog, "u_light_count", struct.pack("i", len(lights)))
            _write(prog, "u_light_pos", bytes(positions))
            _write(prog, "u_light_color", bytes(colors))
        self._use_skins()
        _write(self._unit_prog, "u_emissive_boost", struct.pack("f", EMISSIVE_BOOST))

        if self._terrain_vao is not None:
            self._atlas.use(0)
            _write(self._terrain_prog, "u_atlas", struct.pack("i", 0))
            self._terrain_vao.render()
        if self._water_vao is not None and self._shore is not None:
            self._shore.use(2)
            _write(self._water_prog, "u_shore", struct.pack("i", 2))
            _write(self._water_prog, "u_time", struct.pack("f", self._time))
            self._water_vao.render()
        if self._props_vao is not None:
            self._props_vao.render(instances=len(self._props.boxes))
        if self._instance_count:
            self._unit_vao.render(instances=self._instance_count)
        if self._outline_count:
            _write(self._outline_prog, "u_view_proj", view_proj)
            ctx.cull_face = "front"
            self._outline_vao.render(instances=self._outline_count)
            ctx.cull_face = "back"

    def _decal_pass(self, camera: Camera, decals: list[Decal]) -> None:
        """Shapes painted on the ground, blended over the scene."""
        ctx = self.ctx
        scene = self.post.scene
        assert scene is not None
        ctx.disable(moderngl.CULL_FACE)  # decal quads are flat; draw both sides
        ctx.enable(moderngl.BLEND)
        scene.depth_mask = False
        _write(self._decal_prog, "u_view_proj", camera.view_proj().to_bytes())
        for d in decals:
            prog = self._decal_prog
            _write(prog, "u_center", struct.pack("2f", d.x, d.z))
            _write(prog, "u_radius", struct.pack("f", d.radius))
            _write(prog, "u_height", struct.pack("f", self.ground_height(d.x, d.z)))
            _write(prog, "u_color", struct.pack("3f", *d.color))
            _write(prog, "u_alpha", struct.pack("f", d.alpha))
            _write(prog, "u_intensity", struct.pack("f", d.intensity))
            _write(prog, "u_thickness", struct.pack("f", d.thickness))
            _write(prog, "u_fill", struct.pack("f", d.fill))
            _write(prog, "u_direction", struct.pack("f", d.direction))
            _write(prog, "u_half_angle", struct.pack("f", d.half_angle))
            self._decal_vao.render()
        scene.depth_mask = True
        ctx.disable(moderngl.BLEND)

    def set_ui_atlas(self, atlas: UiAtlas) -> None:
        image = atlas.image
        self._ui_atlas = self.ctx.texture((image.shape[1], image.shape[0]), 4, image.tobytes())
        self._ui_atlas.filter = (moderngl.NEAREST, moderngl.NEAREST)  # crisp pixel font
        self._white = atlas.white

    def draw_ui(
        self, rects: list[Rect], width: int, height: int, target: moderngl.Framebuffer | None = None
    ) -> None:
        """Quads over everything, in window pixels, drawn in list order."""
        rects = rects[:MAX_RECTS]
        if not rects or self._ui_atlas is None:
            return
        ctx = self.ctx
        (target or ctx.screen).use()
        ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
        _write(self._ui_prog, "u_screen", struct.pack("2f", width, height))
        _write(self._ui_prog, "u_texture", struct.pack("i", 0))
        start = 0
        for i in range(1, len(rects) + 1):  # one draw call per run of quads on one texture
            if i < len(rects) and rects[i].texture == rects[start].texture:
                continue
            data = bytearray()
            for r in rects[start:i]:
                uv = r.uv or self._white
                data += struct.pack("13f", r.x, r.y, r.w, r.h, *uv, *r.color, r.sweep)
            self._rects.write(bytes(data))  # GL 3.3 has no base instance: upload each run
            portrait = self._portraits.get(rects[start].texture)
            (portrait[0] if portrait else self._ui_atlas).use(0)
            _write(self._ui_prog, "u_hdr", struct.pack("i", 1 if portrait else 0))
            self._ui_vao.render(instances=i - start)
            start = i
        ctx.disable(moderngl.BLEND)

    def portrait(self, kind: str | None, team: int, live: bool = False) -> int:
        """Handle of a texture showing this hero's model (for Rect.texture).

        Still portraits are drawn once and kept; a live one is redrawn on every call
        (it breathes and looks around a little).
        """
        key = (kind, team, live)
        handle = self._portrait_keys.get(key)
        if handle is None:
            handle = len(self._portraits) + 1
            texture = self.ctx.texture((PORTRAIT_SIZE, PORTRAIT_SIZE), 4, dtype="f2")
            texture.filter = (moderngl.LINEAR, moderngl.LINEAR)
            depth = self.ctx.depth_renderbuffer((PORTRAIT_SIZE, PORTRAIT_SIZE))
            fbo = self.ctx.framebuffer([texture], depth)
            self._portraits[handle] = (texture, fbo)
            self._portrait_keys[key] = handle
            self._draw_portrait(handle, kind, team)
        elif live:
            self._draw_portrait(handle, kind, team)
        return handle

    def _draw_portrait(self, handle: int, kind: str | None, team: int) -> None:
        _, fbo = self._portraits[handle]
        rig = rig_for(kind)
        breathe = 0.015 * math.sin(self._time * 2.1)
        base = PORTRAIT_SPOT + glm.vec3(0.0, breathe, 0.0)
        if rig is not None:
            parts = rig.parts
            top, front = highest_point(rig), front_point(rig)
            matrices = pose_rig(rig, idle(rig, self._time), base.x, base.z, 0.0, base.y)
        else:
            parts = model_for(kind)
            top = max(p.center[1] + p.size[1] / 2 for p in parts)
            front = max(p.center[0] + p.size[0] / 2 for p in parts)
            matrices = pose(parts, base.x, base.z, 0.0, 0.0, base.y)
        turn = 0.55 + 0.12 * math.sin(self._time * 0.7)
        look_at = PORTRAIT_SPOT + glm.vec3(front * 0.35, top * 0.62, 0.0)
        distance = top * 2.1 + front * 0.6
        eye = look_at + glm.vec3(math.cos(turn), 0.32, math.sin(turn)) * distance
        view_proj = glm.perspective(math.radians(30), 1.0, 0.05, 50.0) * glm.lookAt(
            eye, look_at, glm.vec3(0.0, 1.0, 0.0)
        )
        data = self._model_instances(parts, matrices, team)
        self._instances.write(data)
        ctx = self.ctx
        fbo.use()
        fbo.clear(0.0, 0.0, 0.0, 0.0, depth=1.0)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        ctx.disable(moderngl.BLEND)
        prog = self._unit_prog
        self.shadows.texture.use(1)
        self._use_skins()
        _write(prog, "u_view_proj", view_proj.to_bytes())
        _write(prog, "u_eye", eye.to_bytes())
        _write(prog, "u_sun_dir", glm.normalize(glm.vec3(0.6, 0.9, 0.7)).to_bytes())
        _write(prog, "u_sun_color", struct.pack("3f", *SUN_COLOR))
        _write(prog, "u_ambient", struct.pack("3f", *AMBIENT))
        _write(prog, "u_light_count", struct.pack("i", 0))
        _write(prog, "u_emissive_boost", struct.pack("f", EMISSIVE_BOOST * 0.5))
        self._unit_vao.render(instances=len(parts))
        self._instance_count = 0  # the world's instances were overwritten

    def _model_instances(
        self, parts: tuple[Part, ...], matrices: list[glm.mat4], team: int
    ) -> bytes:
        data = bytearray()
        color = team_color(team)
        for part, matrix in zip(parts, matrices, strict=True):
            data += matrix.to_bytes()
            data += struct.pack("4f", *part_color(part, color), part_emissive(part))
            data += _skins(part)
        return bytes(data)

    def _kind(self, u: UnitView) -> str | None:
        return self.unit_kinds[u.kind - 1] if 0 < u.kind <= len(self.unit_kinds) else None

    def _fill_instances(
        self, units: list[UnitView], projectiles: list[ProjectileView], dt: float
    ) -> None:
        """Pose every unit and projectile into the instance buffer."""
        present = {u.id for u in units}
        self.walk.forget_except(present)
        self.animator.forget_except(present)
        self.rig_animator.forget_except(present)
        data = bytearray()
        rims = bytearray()
        count = rim_count = 0
        for u in units:
            posed = self._unit_pose(u, dt)
            if posed is None:
                continue
            parts, matrices = posed
            if count + len(parts) > MAX_INSTANCES:
                break
            y = self.unit_height(u.id, u.pos)
            color = team_color(u.team)
            flash = self.flash.get(u.id, 0.0)
            rim = None if u.dead else self._rim(u)
            for part, matrix in zip(parts, matrices, strict=True):
                r, g, b = part_color(part, color)
                if flash > 0:
                    r, g, b = r + (1 - r) * flash, g + (1 - g) * flash, b + (1 - b) * flash
                emissive = max(part_emissive(part), FLASH_EMISSIVE * flash)
                data += matrix.to_bytes()
                data += struct.pack("4f", r, g, b, emissive) + _skins(part)
                count += 1
                if rim is not None and part_emissive(part) == 0:  # glowing bits need none
                    rims += matrix.to_bytes() + rim
                    rim_count += 1
            if u.flags & UNIT_STUNNED:
                count += self._stun_stars(data, u, y)
        count = self._fill_projectiles(data, count, units, projectiles)
        for pos, color in self.powerups:
            if count + 3 <= MAX_INSTANCES:
                count += self._powerup(data, pos, color)
        if count:
            self._instances.write(bytes(data))
        if rim_count:
            self._outlines.write(bytes(rims))
        self._instance_count = count
        self._outline_count = rim_count

    def _unit_pose(self, u: UnitView, dt: float) -> tuple[tuple[Part, ...], list[glm.mat4]] | None:
        """A unit's parts and their matrices; None if it is not drawn (a hero dead a while).

        Structures stand still (or lie in ruins); heroes play what the animator picks, unless
        `frames` says otherwise (the inspector).
        """
        if u.id in self.posed:
            return self.posed[u.id]
        kind = self._kind(u)
        y = self.unit_height(u.id, u.pos)
        x, z = u.pos.x, u.pos.y
        if kind in self.structure_kinds:
            if u.dead and kind not in WRECKS:
                return None
            parts = WRECKS[kind or ""] if u.dead else model_for(kind)
            return parts, pose(parts, x, z, 0.0, 0.0, y)
        rig = rig_for(kind) if self.use_rigs else None
        if rig is not None:
            return self._rig_pose(u, rig, y, dt)
        parts = model_for(kind)
        swing = self.walk.update(u.id, x, z, dt)
        frame = self.frames.get(u.id)
        if frame is None:
            state = AnimState(u.dead, bool(u.flags & UNIT_STUNNED), u.action)
            frame = self.animator.frame(u.id, parts, state, swing, self._time)
        if frame is None:
            return None
        return parts, pose_frame(parts, x, z, u.facing, frame, y)

    def _rig_pose(
        self, u: UnitView, rig: Rig, y: float, dt: float
    ) -> tuple[tuple[Part, ...], list[glm.mat4]] | None:
        state = AnimState(u.dead, bool(u.flags & UNIT_STUNNED), u.action)
        x, z = u.pos.x, u.pos.y
        rig_pose = self.rig_animator.pose(u.id, rig, state, (x, z), dt, self._time)
        if rig_pose is None:
            return None  # fallen, and gone
        return rig.parts, pose_rig(rig, rig_pose, x, z, u.facing, y)

    def _rim(self, u: UnitView) -> bytes | None:
        """Outline of a unit: only the one under the cursor has one."""
        if self.highlight is None or self.highlight[0] != u.id:
            return None
        return struct.pack("4f", *_linear(self.highlight[1]), OUTLINE_WIDTH)

    def _fill_projectiles(
        self,
        data: bytearray,
        count: int,
        units: list[UnitView],
        projectiles: list[ProjectileView],
    ) -> int:
        owners = {u.id: u for u in units if not u.dead}
        for p in projectiles:
            if count >= MAX_INSTANCES - 64:
                break
            if p.visual in ORB_VISUALS:
                count += self._orb(data, p, units)
                continue
            owner = owners.get(p.owner)
            y = self._projectile_height(p, owner)
            if p.visual == Visual.HOOK and owner is not None:
                start = glm.vec3(owner.pos.x, self.unit_height(owner.id, owner.pos), owner.pos.y)
                count += self._chain(data, start + glm.vec3(0, PROJECTILE_HEIGHT, 0), p.pos, y)
            if p.visual == Visual.HOOK:
                count += self._anchor(data, p, owner, y)
                continue
            size, color = PROJECTILE_LOOKS.get(p.visual, (0.2, (1.0, 1.0, 1.0)))
            m = glm.translate(glm.vec3(p.pos.x, y, p.pos.y))
            m = glm.rotate(m, self._time * 9.0 + p.id, glm.normalize(glm.vec3(1.0, 1.0, 0.3)))
            data += glm.scale(m, glm.vec3(size)).to_bytes()
            data += struct.pack("4f", *color, 1.0) + _PLAIN
            count += 1
        return count

    def _anchor(self, data: bytearray, p: ProjectileView, owner: UnitView | None, y: float) -> int:
        """A thrown anchor: flukes first, pointing away from its thrower."""
        away = p.pos - owner.pos if owner is not None else Vec2(1.0, 0.0)
        facing = math.atan2(away.y, away.x) if away.length() > 1e-4 else 0.0
        for part, m in zip(ANCHOR, pose(ANCHOR, p.pos.x, p.pos.y, facing, 0.0, y), strict=True):
            data += m.to_bytes()
            data += struct.pack("4f", *part_color(part, (1.0, 1.0, 1.0)), 0.0)
            data += _skins(part)
        return len(ANCHOR)

    def _orb_spot(self, p: ProjectileView, units: list[UnitView]) -> tuple[float, float, float]:
        """Where an orb floats: circling the unit holding it, or bobbing where it rests."""
        bob = 0.06 * math.sin(self._time * 2.5 + p.owner)
        holder = None
        if p.visual == Visual.ORB_HELD:  # sent at the holder's position
            holder = min(units, key=lambda u: (u.dead, u.pos.distance_to(p.pos)), default=None)
        if holder is not None:
            angle = self._time * 1.8 + p.owner
            x = p.pos.x + math.cos(angle) * ORB_ORBIT
            z = p.pos.y + math.sin(angle) * ORB_ORBIT
            return x, self.unit_height(holder.id, holder.pos) + ORB_HEIGHT + bob, z
        return p.pos.x, self.ground_height(p.pos.x, p.pos.y) + ORB_HEIGHT + bob, p.pos.y

    def _powerup_spot(self, pos: Vec2) -> tuple[float, float, float]:
        bob = 0.08 * math.sin(self._time * 2.2 + pos.x * 1.7 + pos.y)
        return pos.x, self.ground_height(pos.x, pos.y) + POWERUP_HEIGHT + bob, pos.y

    def _powerup(self, data: bytearray, pos: Vec2, color: tuple[float, float, float]) -> int:
        """A power-up: a glowing gem turning above a small stone, in its own colour."""
        x, y, z = self._powerup_spot(pos)
        light = tuple(c + (1 - c) * 0.55 for c in color)
        for size, tint, spin, glow in ((0.24, color, 1.0, 0.3), (0.13, light, -1.6, 0.6)):
            m = glm.translate(glm.vec3(x, y, z))
            m = glm.rotate(m, self._time * spin, glm.vec3(0.0, 1.0, 0.0))
            m = glm.rotate(m, math.atan(math.sqrt(0.5)), glm.vec3(1.0, 0.0, 0.0))
            m = glm.rotate(m, math.pi / 4, glm.vec3(0.0, 0.0, 1.0))
            data += glm.scale(m, glm.vec3(size)).to_bytes()
            data += struct.pack("4f", *tint, glow) + _PLAIN
        ground = self.ground_height(pos.x, pos.y)
        stone = glm.translate(glm.vec3(x, ground + 0.06, z))
        data += glm.scale(stone, glm.vec3(0.36, 0.12, 0.36)).to_bytes()
        data += struct.pack("4f", 0.55, 0.53, 0.5, 0.0) + _PLAIN
        return 3

    def _orb(self, data: bytearray, p: ProjectileView, units: list[UnitView]) -> int:
        """A glowing orb: two turning cubes make a little star."""
        center = glm.vec3(*self._orb_spot(p, units))
        light = tuple(c + (1 - c) * 0.5 for c in ORB_COLOR)
        for size, color, spin in ((0.30, ORB_COLOR, 1.2), (0.22, light, -1.7)):
            m = glm.translate(center)
            m = glm.rotate(m, self._time * spin, glm.normalize(glm.vec3(0.3, 1.0, 0.2)))
            m = glm.rotate(m, math.pi / 4, glm.vec3(1.0, 0.0, 0.0))
            data += glm.scale(m, glm.vec3(size)).to_bytes()
            data += struct.pack("4f", *color, 0.85) + _PLAIN
        return 2

    def _projectile_height(self, p: ProjectileView, owner: UnitView | None) -> float:
        """Flies at the height it was thrown from; turret bolts dive from the crystal."""
        if owner is None:
            return self.ground_height(p.pos.x, p.pos.y) + PROJECTILE_HEIGHT
        base = self.unit_height(owner.id, owner.pos)
        if self._kind(owner) in self.structure_kinds:
            dist = owner.pos.distance_to(p.pos)
            drop = min(1.0, dist / 4.0)
            return base + TURRET_SHOT_HEIGHT + (PROJECTILE_HEIGHT - TURRET_SHOT_HEIGHT) * drop
        return base + PROJECTILE_HEIGHT

    def _chain(self, data: bytearray, start: glm.vec3, end: Vec2, end_y: float) -> int:
        """Heavy links from the thrower to its anchor."""
        stop = glm.vec3(end.x, end_y, end.y)
        links = min(96, int(glm.distance(start, stop) / CHAIN_LINK_SPACING))
        for i in range(1, links):
            p = glm.mix(start, stop, i / links)
            size = glm.vec3(0.10, 0.10, 0.10) if i % 2 else glm.vec3(0.13, 0.08, 0.13)
            data += glm.scale(glm.translate(p), size).to_bytes()
            data += struct.pack("4f", *FIXED_COLORS["chain"], 0.0) + CHAIN_SKIN
        return max(0, links - 1)

    def _stun_stars(self, data: bytearray, u: UnitView, y: float) -> int:
        for i in range(STUN_STARS):
            angle = self._time * 4.0 + i * math.tau / STUN_STARS
            x, z = u.pos.x + math.cos(angle) * 0.3, u.pos.y + math.sin(angle) * 0.3
            m = glm.translate(glm.vec3(x, y + STUN_HEIGHT, z))
            m = glm.rotate(m, self._time * 6.0, glm.vec3(0.0, 1.0, 0.0))
            data += glm.scale(m, glm.vec3(0.11)).to_bytes()
            data += struct.pack("4f", 1.0, 0.9, 0.3, 1.0) + _PLAIN
        return STUN_STARS

    def _program(self, name: str, fragment: str | None = None) -> moderngl.Program:
        return self.ctx.program(
            vertex_shader=_shader(f"{name}.vert"),
            fragment_shader=_shader(f"{fragment or name}.frag"),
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
