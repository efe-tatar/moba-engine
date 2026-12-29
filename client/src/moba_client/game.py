"""The 3D game client: window loop, camera control, input, drawing."""

import time
from typing import TYPE_CHECKING

import glfw
import moderngl

from moba_client.connection import Connection
from moba_client.input import DEFAULT_BINDINGS, Action, key_label
from moba_client.render.camera import Camera
from moba_client.render.renderer import Decal, Renderer, team_color
from moba_shared.geometry import Vec2
from moba_shared.protocol import MoveOrder, StopOrder

if TYPE_CHECKING:  # this name only exists in glfw's type stubs
    from glfw import _GLFWwindowPointerT as Window  # pyright: ignore[reportPrivateUsage]

EDGE_SCROLL_PX = 12
PAN_SPEED = 0.9
"""Camera pan speed, in screen heights per second."""
REPEAT_MOVE_INTERVAL = 0.12
"""How often a held right mouse button re-sends the move target."""
CLICK_MARKER_TIME = 0.5
TITLE_INTERVAL = 0.5


class GameClient:
    def __init__(self, window: "Window", conn: Connection) -> None:
        self.window = window
        self.conn = conn
        self.bindings = dict(DEFAULT_BINDINGS)
        self.ctx = moderngl.create_context()
        self.renderer = Renderer(self.ctx)
        self.camera = Camera()
        self.camera_locked = False
        self._map_ready = False
        self._centered_once = False
        self._click: tuple[Vec2, float] | None = None
        self._last_move_sent = 0.0
        self._last_title = 0.0

        glfw.set_key_callback(window, self._on_key)
        glfw.set_mouse_button_callback(window, self._on_mouse_button)
        glfw.set_scroll_callback(window, self._on_scroll)
        glfw.set_framebuffer_size_callback(window, self._on_resize)
        self._on_resize(window, *glfw.get_framebuffer_size(window))

    def run(self) -> None:
        last = time.perf_counter()
        while not glfw.window_should_close(self.window):
            glfw.poll_events()
            now = time.perf_counter()
            dt, last = min(now - last, 0.1), now
            self.conn.update(time.monotonic())
            if self.conn.map is not None and not self._map_ready:
                self.renderer.set_map(self.conn.map.grid)
                self._map_ready = True
            self.conn.session.snapshots.advance(dt)
            self._update(now, dt)
            glfw.swap_buffers(self.window)
        self.conn.close()

    # --- per frame ------------------------------------------------------------------------

    def _update(self, now: float, dt: float) -> None:
        units = self.conn.session.snapshots.units()
        me = next((u for u in units if u.id == self.conn.my_unit_id), None)
        if me is not None and not self._centered_once:
            self.camera.target = me.pos
            self._centered_once = True

        follow = self.camera_locked or self._held(Action.CAMERA_CENTER)
        if follow and me is not None:
            self.camera.target = me.pos
        else:
            self._pan_camera(dt)

        right_held = glfw.get_mouse_button(self.window, glfw.MOUSE_BUTTON_RIGHT) == glfw.PRESS
        if right_held and now - self._last_move_sent >= REPEAT_MOVE_INTERVAL:
            self._move_to_cursor(now)

        decals: list[Decal] = []
        if me is not None:
            decals.append(Decal(me.pos.x, me.pos.y, 0.55, team_color(me.team), 0.9, 0.14))
        if self._click is not None:
            pos, at = self._click
            age = (now - at) / CLICK_MARKER_TIME
            if age < 1.0:
                radius = 0.45 - 0.25 * age
                decals.append(Decal(pos.x, pos.y, radius, (0.55, 1.0, 0.45), 1.0 - age, 0.3))

        self.renderer.draw(self.camera, units, decals, dt)
        if now - self._last_title >= TITLE_INTERVAL:
            self._last_title = now
            self._update_title()

    def _pan_camera(self, dt: float) -> None:
        dx = dy = 0.0
        if self._held_key(glfw.KEY_LEFT):
            dx -= 1
        if self._held_key(glfw.KEY_RIGHT):
            dx += 1
        if self._held_key(glfw.KEY_UP):
            dy -= 1
        if self._held_key(glfw.KEY_DOWN):
            dy += 1
        if glfw.get_window_attrib(self.window, glfw.FOCUSED) and glfw.get_window_attrib(
            self.window, glfw.HOVERED
        ):
            mx, my = glfw.get_cursor_pos(self.window)
            w, h = glfw.get_window_size(self.window)
            dx += (mx >= w - EDGE_SCROLL_PX) - (mx <= EDGE_SCROLL_PX)
            dy += (my >= h - EDGE_SCROLL_PX) - (my <= EDGE_SCROLL_PX)
        if dx or dy:
            speed = PAN_SPEED * self.camera.distance * dt
            bounds = None
            if self.conn.map is not None:
                bounds = (float(self.conn.map.grid.width), float(self.conn.map.grid.height))
            self.camera.pan(dx * speed, dy * speed, bounds)

    def _move_to_cursor(self, now: float) -> None:
        target = self._cursor_ground_point()
        if target is None:
            return
        self._last_move_sent = now
        if self._click is None or self._click[0].distance_to(target) > 0.05:
            self.conn.order(MoveOrder(target))
        self._click = (target, now)

    def _cursor_ground_point(self) -> Vec2 | None:
        mx, my = glfw.get_cursor_pos(self.window)
        w, h = glfw.get_window_size(self.window)
        if w == 0 or h == 0:
            return None
        return self.camera.ground_point(2 * mx / w - 1, 1 - 2 * my / h)

    def _update_title(self) -> None:
        keys = " ".join(
            key_label(self.bindings[a])
            for a in (Action.ABILITY_1, Action.ABILITY_2, Action.ABILITY_3, Action.ABILITY_4)
        )
        lock = key_label(self.bindings[Action.CAMERA_LOCK])
        camera = "locked" if self.camera_locked else "free"
        glfw.set_window_title(
            self.window,
            f"MOBA | {self.conn.status_text()} | abilities {keys} | {lock}: camera ({camera})",
        )

    def _held(self, action: Action) -> bool:
        return self._held_key(self.bindings[action])

    def _held_key(self, key: int) -> bool:
        return glfw.get_key(self.window, key) == glfw.PRESS

    # --- callbacks ------------------------------------------------------------------------

    def _on_key(self, _window: "Window", key: int, _scancode: int, action: int, _mods: int) -> None:
        if action != glfw.PRESS:
            return
        if key == self.bindings[Action.CAMERA_LOCK]:
            self.camera_locked = not self.camera_locked
        elif key == self.bindings[Action.STOP]:
            self.conn.order(StopOrder())
            self._click = None
        elif key == self.bindings[Action.QUIT]:
            glfw.set_window_should_close(self.window, True)

    def _on_mouse_button(self, _window: "Window", button: int, action: int, _mods: int) -> None:
        if button == glfw.MOUSE_BUTTON_RIGHT and action == glfw.PRESS:
            self._move_to_cursor(time.perf_counter())

    def _on_scroll(self, _window: "Window", _dx: float, dy: float) -> None:
        self.camera.zoom(dy)

    def _on_resize(self, _window: "Window", width: int, height: int) -> None:
        if width > 0 and height > 0:
            self.ctx.viewport = (0, 0, width, height)
            self.camera.aspect = width / height
