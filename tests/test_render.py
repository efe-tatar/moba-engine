"""Rendering logic that runs without a GPU, plus one GPU smoke test."""

import math

import numpy as np
import pytest
from helpers import make_map
from pyglm import glm

from moba_client.interpolation import ProjectileView, UnitView
from moba_client.render.camera import Camera
from moba_client.render.hero_model import (
    DRAKE,
    HUMANOID,
    MODELS,
    WRECKS,
    Part,
    WalkAnimator,
    model_for,
    pose,
)
from moba_client.render.props import build_props
from moba_client.render.renderer import Decal, Rect, Renderer
from moba_client.render.skins import PAINT, SKIN_TILES, TINT, build_skins, tile_index
from moba_client.render.skins import TILE as SKIN_TILE
from moba_client.render.textures import ATLAS_TILES, TILE, build_atlas
from moba_client.render.ui_atlas import UiAtlas
from moba_client.render.voxels import (
    AO_LEVELS,
    DEEP,
    MATERIALS,
    SEA_FLOOR,
    SLAB,
    VERTEX_FLOATS,
    WATER_Y,
    BlockWorld,
    MapError,
    build_terrain,
)
from moba_client.render.water import SHORE_TEXELS, shore_distances
from moba_shared.geometry import Vec2


def faces(*rows: str) -> int:
    return len(build_terrain(make_map(*rows))) // VERTEX_FLOATS // 6


def test_single_floor_column_shows_top_and_four_sides() -> None:
    # At the edge of the void a grass column is one block thick: top + 4 sides.
    assert faces(".") == 1 + 4


def test_hidden_faces_between_blocks_are_skipped() -> None:
    assert faces("..") == 2 + 6  # the shared side faces disappear


def test_void_has_no_blocks() -> None:
    assert faces("~") == 0


def test_wall_is_one_block_taller() -> None:
    # Wall top + 4 sides of the wall block + 4 sides of the floor block below it.
    assert faces("#") == 1 + 4 + 4


def test_islands_get_thicker_away_from_the_void() -> None:
    world = BlockWorld(make_map(*["......."] * 7))
    edge, middle = world.column(0, 3), world.column(3, 3)
    assert edge is not None and middle is not None
    assert edge.bottom == -1
    assert middle.bottom == -MATERIALS["g"].depth  # capped by the material's depth


def test_heights_raise_the_surface_and_slabs_add_half_a_step() -> None:
    world = BlockWorld(make_map("...", heights="2..", decor=".s."))
    assert world.top(0, 0) == 1  # surface block on layer 1: standing height 2
    assert world.surface(0.5, 0.5) == 2.0
    assert world.surface(1.5, 0.5) == SLAB
    assert world.surface(2.5, 0.5) == 0.0


def test_pillars_and_spires_reach_down_into_the_mist() -> None:
    world = BlockWorld(make_map(".~", decor="PR"))
    pillar, spire = world.column(0, 0), world.column(1, 0)
    assert pillar is not None and pillar.bottom == DEEP
    assert spire is not None and spire.top < -2  # far below the floor


def test_on_water_hulls_reach_into_the_sea_but_planks_hang_above_it() -> None:
    world = BlockWorld(make_map("~...~", materials=".dwp.", heights=".111.", void="water"))
    hull, plank = world.column(1, 0), world.column(3, 0)
    assert hull is not None and plank is not None
    assert hull.bottom == SEA_FLOOR  # no taper on water: the side goes down into the sea
    assert plank.bottom > WATER_Y
    assert world.in_water(1, 0) and not world.in_water(3, 0)
    assert not BlockWorld(make_map("~.~", materials=".w.")).in_water(1, 0)  # sky: no sea


def test_over_the_void_units_stay_at_the_nearest_floors_height() -> None:
    world = BlockWorld(make_map("..~~", heights="11..", void="water"))
    assert world.surface(2.5, 0.5) == 1.0  # dragged across the water at deck height


def test_foam_is_measured_from_the_hulls() -> None:
    world = BlockWorld(
        make_map("~~~~~", "~~.~~", "~~~~~", materials=".....\n..w..\n.....", void="water")
    )
    shore = shore_distances(world)
    assert shore.shape == (3 * SHORE_TEXELS, 5 * SHORE_TEXELS)
    inside = shore[1 * SHORE_TEXELS + 1, 2 * SHORE_TEXELS + 1]
    beside = shore[1 * SHORE_TEXELS + 1, 3 * SHORE_TEXELS + 1]  # just right of the hull
    far = shore[1 * SHORE_TEXELS + 1, 4 * SHORE_TEXELS + 3]
    assert inside == 0.0
    assert 0.0 < beside < far


def test_masts_turn_across_the_ship_they_stand_on() -> None:
    def yard_axis(*rows: str) -> str:
        props = build_props(BlockWorld(make_map(*rows, decor="...\n.M.\n...")), [])
        yard = max(props.boxes, key=lambda b: glm.length(glm.vec3(b.matrix[2])))  # the longest
        return "x" if abs(yard.matrix[2].x) > abs(yard.matrix[2].z) else "z"

    assert yard_axis("~~~", "...", "~~~") == "z"  # a ship running along x: yards span z
    assert yard_axis("~.~", "~.~", "~.~") == "x"


def test_unknown_materials_are_rejected() -> None:
    with pytest.raises(MapError, match="material"):
        BlockWorld(make_map("..", materials="gZ"))


def test_railings_line_the_void_but_not_walls() -> None:
    open_edges = build_props(BlockWorld(make_map("~.~")), [(1.0, 0.0, 0.0)]).boxes
    walled = build_props(BlockWorld(make_map("###", "#.#", "###")), [(1.0, 0.0, 0.0)]).boxes
    sparkle = 0.5  # sparkles are emissive; railings are not
    rails = [b for b in open_edges if b.emissive < sparkle]
    assert len(rails) > 4
    assert not [b for b in walled if b.emissive < sparkle and b.matrix[3].y > -1]


def test_lanterns_give_light() -> None:
    props = build_props(BlockWorld(make_map("#", decor="L")), [(1.0, 0.0, 0.0)])
    assert len(props.lights) == 1
    assert props.lights[0].pos[1] > 1.0  # on top of the wall


def test_ground_point_follows_raised_floors() -> None:
    camera = Camera()
    camera.target = Vec2(5.0, 5.0)
    flat = camera.ground_point(0.0, 0.0)
    raised = camera.ground_point(0.0, 0.0, lambda _x, _z: 2.0)
    assert flat is not None and raised is not None
    assert raised.y > flat.y  # the ray meets the raised floor before reaching y = 0


def test_corners_next_to_walls_are_darker() -> None:
    data = build_terrain(make_map("#.", "..")).reshape(-1, VERTEX_FLOATS)
    floor_tops = data[(data[:, 1] == 0.0) & (data[:, 6] == 1.0)]  # y = 0, normal up
    ao_at = {(float(v[0]), float(v[2])): float(v[8]) for v in floor_tops}
    assert ao_at[(1.0, 1.0)] < 1.0  # the corner touching the wall block
    assert ao_at[(2.0, 2.0)] == AO_LEVELS[3]  # the far corner is fully lit


def test_atlas_size() -> None:
    atlas = build_atlas()
    assert atlas.shape == (TILE, TILE * ATLAS_TILES, 4)
    assert (build_atlas() == atlas).all()  # deterministic


def test_screen_center_hits_the_camera_target() -> None:
    camera = Camera()
    camera.target = Vec2(7.0, 4.0)
    hit = camera.ground_point(0.0, 0.0)
    assert hit is not None
    assert hit.x == pytest.approx(7.0, abs=1e-3)
    assert hit.y == pytest.approx(4.0, abs=1e-3)


def test_top_of_screen_is_further_north() -> None:
    camera = Camera()
    top, bottom = camera.ground_point(0.0, 0.8), camera.ground_point(0.0, -0.8)
    assert top is not None and bottom is not None
    assert top.y < bottom.y  # smaller grid y = higher on screen, like the map file


def test_zoom_stays_in_range() -> None:
    camera = Camera()
    camera.zoom(100)
    near = camera.distance
    camera.zoom(-100)
    assert near < camera.distance


def test_hero_faces_its_walking_direction() -> None:
    for parts in (HUMANOID, DRAKE):
        body = next(i for i, part in enumerate(parts) if part.swing == 0)  # after the limbs
        for facing in (0.0, math.pi / 2, -2.0):
            matrices = pose(parts, 0.0, 0.0, facing, 0.0)
            # Unit cube's +x face centre, in world space: the front of the body.
            front: glm.vec4 = matrices[body] * glm.vec4(0.5, 0.0, 0.0, 1.0)
            direction = Vec2(front.x, front.z)
            assert direction.angle() == pytest.approx(facing, abs=1e-5)
        assert len(pose(parts, 0, 0, 0, 0)) == len(parts)


def test_heroes_get_their_own_model() -> None:
    assert model_for("yusuf") is DRAKE
    assert model_for("someone_new") is HUMANOID
    assert model_for(None) is HUMANOID


def test_to_screen_is_the_inverse_of_ground_point() -> None:
    camera = Camera()
    camera.target = Vec2(5.0, 5.0)
    screen = camera.to_screen(Vec2(6.0, 4.0), 0.0, 1280, 720)
    assert screen is not None
    ground = camera.ground_point(screen[0] / 640 - 1, 1 - screen[1] / 360)
    assert ground is not None
    assert ground.x == pytest.approx(6.0, abs=1e-3)
    assert ground.y == pytest.approx(4.0, abs=1e-3)


def test_walk_swing_only_while_moving() -> None:
    walk = WalkAnimator()
    swings = [walk.update(1, 0.1 * i, 0.0, 1 / 60) for i in range(60)]
    assert max(abs(s) for s in swings) > 0.3
    still = [walk.update(1, 5.9, 0.0, 1 / 60) for _ in range(120)]
    assert abs(still[-1]) < 0.01


def test_renderer_draws_a_frame() -> None:
    glfw = pytest.importorskip("glfw")
    moderngl = pytest.importorskip("moderngl")
    if not glfw.init():
        pytest.skip("no display")
    try:
        glfw.window_hint(glfw.VISIBLE, False)
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        window = glfw.create_window(64, 64, "test", None, None)
        if not window:
            pytest.skip("no OpenGL 3.3")
        glfw.make_context_current(window)
        renderer = Renderer(moderngl.create_context())
        game_map = make_map(
            "~....", ".o.#.", "....~", decor="....L\n.H.0b\n.s...", heights="....1\n.....\n....."
        )
        renderer.set_map(game_map)
        camera = Camera()
        camera.target = Vec2(1.5, 1.5)
        unit = UnitView(1, 0, Vec2(0.5, 0.5), 0.0)
        renderer.unit_kinds = ("yusuf", "turret")
        renderer.structure_kinds = frozenset({"turret"})
        units = [
            unit,
            UnitView(2, 1, Vec2(2.5, 2.5), 1.0, kind=1),
            UnitView(4, 1, Vec2(1.5, 1.5), 0.0, kind=2),
            UnitView(5, 0, Vec2(3.5, 1.5), 0.0, kind=2, dead=True),
        ]
        projectiles = [ProjectileView(3, 2, 1, Vec2(1.5, 1.5)), ProjectileView(6, 4, 7, Vec2(2, 2))]
        decals = [
            Decal(0.5, 0.5, 0.5, (1, 1, 1), 1.0),
            Decal(1.5, 1.5, 2.0, (1, 0.5, 0), 0.6, 0.1, 0.6, 0.3, 0.6),
        ]
        renderer.draw(camera, units, projectiles, decals, 1 / 60)
        assert renderer._outline_count == 0  # pyright: ignore[reportPrivateUsage]
        renderer.highlight, renderer.flash = (4, (0.9, 0.25, 0.2)), {2: 0.7}
        renderer.draw(camera, units, projectiles, decals, 1 / 60)
        assert renderer._outline_count > 0  # pyright: ignore[reportPrivateUsage]
        renderer.set_ui_atlas(UiAtlas({}))
        portrait = renderer.portrait("hooker", 1, live=True)
        assert renderer.portrait("hooker", 1, live=True) == portrait  # kept, redrawn
        rects = [
            Rect(10, 10, 50, 8, (1, 0, 0, 1)),
            Rect(0, 0, 32, 32, (1, 1, 1, 1), (0, 1, 1, 0), portrait),
            Rect(20, 20, 9, 9, (1, 1, 1, 1), sweep=0.4),
        ]
        renderer.draw_ui(rects, 64, 64)
        assert renderer.ctx.error == "GL_NO_ERROR"
    finally:
        glfw.terminate()


def test_skins_tint_or_paint_every_pixel() -> None:
    atlas = build_skins()
    assert atlas.shape == (SKIN_TILE, SKIN_TILE * len(SKIN_TILES), 4)
    assert set(np.unique(atlas[:, :, 3])) <= {TINT, PAINT}
    face = atlas[
        :, SKIN_TILES["face_witch"] * SKIN_TILE : (SKIN_TILES["face_witch"] + 1) * SKIN_TILE
    ]
    assert (face[:, :, 3] == PAINT).sum() > 20  # eyes, fringe, lips are painted


def test_every_model_part_uses_a_known_skin() -> None:
    for parts in (*MODELS.values(), HUMANOID, *WRECKS.values()):
        for part in parts:
            for name in (part.texture, part.front):
                assert not name or name in SKIN_TILES, name
            assert tile_index(part.texture) >= -1


def test_a_tilted_part_turns_about_its_own_centre() -> None:
    part = Part((1.0, 0.1, 0.1), (0.5, 1.0, 0.0), 0.0, 0.0, "iron", tilt=math.pi / 2)
    (m,) = pose((part,), 0.0, 0.0, 0.0, 0.0)
    centre: glm.vec4 = m * glm.vec4(0.0, 0.0, 0.0, 1.0)
    tip: glm.vec4 = m * glm.vec4(0.5, 0.0, 0.0, 1.0)  # its front end now points up
    assert (centre.x, centre.y) == pytest.approx((0.5, 1.0))
    assert (tip.x, tip.y) == pytest.approx((0.5, 1.5))
