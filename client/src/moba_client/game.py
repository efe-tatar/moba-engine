"""The 3D game client: window loop, camera control, input, drawing."""

import time
from typing import TYPE_CHECKING

import glfw
import moderngl

from moba_client import hud
from moba_client.connection import Connection
from moba_client.icons import load_icons
from moba_client.input import ABILITY_ACTIONS, DEFAULT_BINDINGS, Action, key_label
from moba_client.interpolation import UnitView
from moba_client.render.camera import Camera
from moba_client.render.renderer import Decal, Renderer, team_color
from moba_client.render.ui_atlas import UiAtlas
from moba_shared.geometry import Vec2
from moba_shared.protocol import AttackOrder, CastOrder, MoveOrder, StopOrder

if TYPE_CHECKING:  # this name only exists in glfw's type stubs
    from glfw import _GLFWwindowPointerT as Window  # pyright: ignore[reportPrivateUsage]

WINDOW_SIZE = (1280, 720)
"""Size of the window when not full screen."""
EDGE_SCROLL_PX = 12
PAN_SPEED = 0.9
"""Camera pan speed, in screen heights per second."""
REPEAT_MOVE_INTERVAL = 0.12
"""How often a held right mouse button re-sends the move target."""
CLICK_MARKER_TIME = 0.5
TITLE_INTERVAL = 0.5
PICK_HEIGHT = 0.55
"""Height of a unit's centre, for clicking on it."""
PICK_RADIUS = 0.6
"""How far from a unit's centre (in cells) a click still selects it."""
STRUCTURE_PICK_HEIGHT = 1.4
STRUCTURE_PICK_RADIUS = 1.2


class GameClient:
    def __init__(self, window: "Window", conn: Connection) -> None:
        self.window = window
        self.conn = conn
        self.bindings = dict(DEFAULT_BINDINGS)
        self.ctx = moderngl.create_context()
        self.renderer = Renderer(self.ctx)
        self.renderer.unit_kinds = conn.data.unit_kinds
        self.renderer.structure_kinds = frozenset(conn.data.structures)
        self.atlas = UiAtlas(load_icons(conn.data_dir))
        self.renderer.set_ui_atlas(self.atlas)
        self.camera = Camera()
        self.camera_locked = False
        self._map_ready = False
        self._centered_once = False
        self._click: tuple[Vec2, float] | None = None
        self._right_drag_moves = False
        self._last_move_sent = 0.0
        self._last_title = 0.0
        self._units: list[UnitView] = []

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
                self.renderer.set_map(self.conn.map)
                self._map_ready = True
            self.conn.session.snapshots.advance(dt)
            self._update(now, dt)
            glfw.swap_buffers(self.window)
        self.conn.close()

    # --- per frame ------------------------------------------------------------------------

    def _update(self, now: float, dt: float) -> None:
        snapshots = self.conn.session.snapshots
        self._units = snapshots.units()
        me = self._me()
        if me is not None and not self._centered_once:
            self.camera.target = me.pos
            self._centered_once = True

        follow = self.camera_locked or self._held(Action.CAMERA_CENTER)
        if follow and me is not None and not me.dead:
            self.camera.target = me.pos
        else:
            self._pan_camera(dt)

        right_held = glfw.get_mouse_button(self.window, glfw.MOUSE_BUTTON_RIGHT) == glfw.PRESS
        if (
            right_held
            and self._right_drag_moves
            and now - self._last_move_sent >= REPEAT_MOVE_INTERVAL
        ):
            self._move_to_cursor(now)

        decals: list[Decal] = []
        if me is not None and not me.dead:
            decals.append(Decal(me.pos.x, me.pos.y, 0.55, team_color(me.team), 0.9, 0.14))
        if self._click is not None:
            pos, at = self._click
            age = (now - at) / CLICK_MARKER_TIME
            if age < 1.0:
                radius = 0.45 - 0.25 * age
                decals.append(Decal(pos.x, pos.y, radius, (0.55, 1.0, 0.45), 1.0 - age, 0.3))
        decals += hud.status_decals(self._units)
        decals += hud.event_decals(snapshots.events())

        self.renderer.draw(self.camera, self._units, snapshots.projectiles(), decals, dt)
        self._draw_hud()
        if now - self._last_title >= TITLE_INTERVAL:
            self._last_title = now
            self._update_title()

    def _draw_hud(self) -> None:
        w, h = glfw.get_framebuffer_size(self.window)
        win_w, win_h = glfw.get_window_size(self.window)
        mx, my = glfw.get_cursor_pos(self.window)
        if win_w and win_h:
            mx, my = mx * w / win_w, my * h / win_h
        session = self.conn.session
        latest = session.snapshots.latest
        accept = session.accept
        state = hud.HudInput(
            width=w,
            height=h,
            data=self.conn.data,
            camera=self.camera,
            units=self._units,
            me=latest.me if latest else None,
            my_unit=self.conn.my_unit_id,
            my_player=accept.player_id if accept else None,
            tick=latest.tick if latest else 0,
            tick_rate=accept.tick_rate if accept else 30,
            scoreboard=session.scoreboard,
            teams=self.conn.map.teams if self.conn.map else 0,
            key_labels=tuple(key_label(self.bindings[a]) for a in ABILITY_ACTIONS),
            mouse=(mx, my),
            show_scoreboard=self._held(Action.SCOREBOARD),
            height_of=lambda u: self.renderer.unit_height(u.id, u.pos),
            portrait=self.renderer.portrait,
        )
        self.renderer.draw_ui(hud.build_hud(state, self.atlas), w, h)

    def _me(self) -> UnitView | None:
        return next((u for u in self._units if u.id == self.conn.my_unit_id), None)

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

    # --- orders ---------------------------------------------------------------------------

    def _right_click(self, now: float) -> None:
        enemy = self._enemy_under_cursor()
        if enemy is not None:
            self._right_drag_moves = False
            self.conn.order(AttackOrder(enemy.id))
            self._click = None
            return
        self._right_drag_moves = True
        self._move_to_cursor(now)

    def _move_to_cursor(self, now: float) -> None:
        target = self._cursor_ground_point()
        if target is None:
            return
        self._last_move_sent = now
        if self._click is None or self._click[0].distance_to(target) > 0.05:
            self.conn.order(MoveOrder(target))
        self._click = (target, now)

    def _cast(self, slot: int) -> None:
        target = self._cursor_ground_point()
        if target is not None:
            self.conn.order(CastOrder(slot, target))

    def _enemy_under_cursor(self) -> UnitView | None:
        mx, my = glfw.get_cursor_pos(self.window)
        w, h = glfw.get_window_size(self.window)
        me = self._me()
        best: tuple[float, UnitView] | None = None
        for u in self._units:
            if u.dead or u.id == self.conn.my_unit_id or (me is not None and u.team == me.team):
                continue
            structure = hud.is_structure(u, self.conn.data)
            radius = STRUCTURE_PICK_RADIUS if structure else PICK_RADIUS
            height = self.renderer.unit_height(u.id, u.pos)
            height += STRUCTURE_PICK_HEIGHT if structure else PICK_HEIGHT
            center = self.camera.to_screen(u.pos, height, w, h)
            edge = self.camera.to_screen(u.pos + Vec2(radius, 0), height, w, h)
            if center is None or edge is None:
                continue
            radius = abs(edge[0] - center[0])
            distance = ((mx - center[0]) ** 2 + (my - center[1]) ** 2) ** 0.5
            if distance <= radius and (best is None or distance < best[0]):
                best = (distance, u)
        return best[1] if best else None

    def _cursor_ground_point(self) -> Vec2 | None:
        mx, my = glfw.get_cursor_pos(self.window)
        w, h = glfw.get_window_size(self.window)
        if w == 0 or h == 0:
            return None
        return self.camera.ground_point(2 * mx / w - 1, 1 - 2 * my / h, self.renderer.ground_height)

    def _update_title(self) -> None:
        keys = " ".join(key_label(self.bindings[a]) for a in ABILITY_ACTIONS)
        lock = key_label(self.bindings[Action.CAMERA_LOCK])
        camera = "locked" if self.camera_locked else "free"
        status = self.conn.status_text()
        latest = self.conn.session.snapshots.latest
        if latest is not None and latest.me.respawn_in > 0:
            status += f" | DEAD, respawn in {latest.me.respawn_in:.0f}s"
        glfw.set_window_title(
            self.window, f"MOBA | {status} | abilities {keys} | {lock}: camera ({camera})"
        )

    def _held(self, action: Action) -> bool:
        return self._held_key(self.bindings[action])

    def _held_key(self, key: int) -> bool:
        return glfw.get_key(self.window, key) == glfw.PRESS

    # --- callbacks ------------------------------------------------------------------------

    def _on_key(self, _window: "Window", key: int, _scancode: int, action: int, _mods: int) -> None:
        if action != glfw.PRESS:
            return
        for slot, ability_action in enumerate(ABILITY_ACTIONS):
            if key == self.bindings[ability_action]:
                self._cast(slot)
                return
        if key == self.bindings[Action.CAMERA_LOCK]:
            self.camera_locked = not self.camera_locked
        elif key == self.bindings[Action.STOP]:
            self.conn.order(StopOrder())
            self._click = None
        elif key == self.bindings[Action.FULLSCREEN]:
            self._toggle_fullscreen()
        elif key == self.bindings[Action.QUIT]:
            glfw.set_window_should_close(self.window, True)

    def _toggle_fullscreen(self) -> None:
        """Between full screen on the current monitor and a centred window."""
        window = self.window
        if glfw.get_window_monitor(window):
            monitor = glfw.get_primary_monitor()
            mode = glfw.get_video_mode(monitor)
            w, h = WINDOW_SIZE
            x, y = (mode.size.width - w) // 2, (mode.size.height - h) // 2
            # None means windowed (GLFW docs); the type stubs do not allow it.
            glfw.set_window_monitor(window, None, x, y, w, h, 0)  # pyright: ignore[reportArgumentType]
        else:
            monitor = glfw.get_primary_monitor()
            mode = glfw.get_video_mode(monitor)
            glfw.set_window_monitor(
                window, monitor, 0, 0, mode.size.width, mode.size.height, mode.refresh_rate
            )

    def _on_mouse_button(self, _window: "Window", button: int, action: int, _mods: int) -> None:
        if button == glfw.MOUSE_BUTTON_RIGHT and action == glfw.PRESS:
            self._right_click(time.perf_counter())

    def _on_scroll(self, _window: "Window", _dx: float, dy: float) -> None:
        self.camera.zoom(dy)

    def _on_resize(self, _window: "Window", width: int, height: int) -> None:
        if width > 0 and height > 0:
            self.ctx.viewport = (0, 0, width, height)
            self.camera.aspect = width / height
