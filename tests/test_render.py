"""Rendering logic that runs without a GPU, plus one GPU smoke test."""

import math

import pytest
from helpers import make_map
from pyglm import glm

from moba_client.interpolation import ProjectileView, UnitView
from moba_client.render.camera import Camera
from moba_client.render.hero_model import DRAKE, HUMANOID, WalkAnimator, model_for, pose
from moba_client.render.renderer import Decal, Rect, Renderer
from moba_client.render.textures import ATLAS_TILES, TILE, build_atlas
from moba_client.render.voxels import AO_LEVELS, ISLAND_DEPTH, VERTEX_FLOATS, build_terrain
from moba_shared.geometry import Vec2


def faces(grid_rows: tuple[str, ...]) -> int:
    return len(build_terrain(make_map(*grid_rows).grid)) // VERTEX_FLOATS // 6


def test_single_floor_column_shows_top_and_four_sides() -> None:
    # Top face + 4 sides for each of the ISLAND_DEPTH blocks (bottom faces are skipped).
    assert faces((".",)) == 1 + 4 * ISLAND_DEPTH


def test_hidden_faces_between_blocks_are_skipped() -> None:
    assert faces(("..",)) == 2 + 6 * ISLAND_DEPTH  # the shared side faces disappear


def test_void_has_no_blocks() -> None:
    assert faces(("~",)) == 0


def test_wall_is_one_block_taller() -> None:
    # Wall top + 4 sides of the wall block + 4 sides of each block below it.
    assert faces(("#",)) == 1 + 4 + 4 * ISLAND_DEPTH


def test_corners_next_to_walls_are_darker() -> None:
    data = build_terrain(make_map("#.", "..").grid).reshape(-1, VERTEX_FLOATS)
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
    for parts, body in ((HUMANOID, 2), (DRAKE, 4)):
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
        renderer.set_map(make_map("...", ".#.", "...").grid)
        camera = Camera()
        camera.target = Vec2(1.5, 1.5)
        unit = UnitView(1, 0, Vec2(0.5, 0.5), 0.0)
        renderer.hero_ids = ("yusuf",)
        units = [unit, UnitView(2, 1, Vec2(2.5, 2.5), 1.0, hero=1)]
        projectiles = [ProjectileView(3, 2, 1, Vec2(1.5, 1.5))]
        decals = [
            Decal(0.5, 0.5, 0.5, (1, 1, 1), 1.0),
            Decal(1.5, 1.5, 2.0, (1, 0.5, 0), 0.6, 0.1, 0.6, 0.3, 0.6),
        ]
        renderer.draw(camera, units, projectiles, decals, 1 / 60)
        renderer.draw_ui([Rect(10, 10, 50, 8, (1, 0, 0, 1))], 64, 64)
        assert renderer.ctx.error == "GL_NO_ERROR"
    finally:
        glfw.terminate()
