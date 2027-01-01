"""The 3D game client: start menu, window loop, camera control, input, drawing."""

import math
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

import glfw
import moderngl

from moba_client import hud, menu
from moba_client.connection import Connection
from moba_client.discovery import ServerBrowser
from moba_client.feedback import Feedback
from moba_client.icons import load_icons
from moba_client.input import ABILITY_ACTIONS, DEFAULT_BINDINGS, Action, key_label
from moba_client.interpolation import UnitView
from moba_client.render.camera import Camera
from moba_client.render.renderer import Decal, Renderer, team_color
from moba_client.render.ui_atlas import UiAtlas
from moba_client.session import SessionState
from moba_client.settings import Settings, save_settings
from moba_shared.data_reader import DataError
from moba_shared.game_data import GameData
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData, MapError, load_map, map_file
from moba_shared.protocol import AttackMoveOrder, AttackOrder, CastOrder, MoveOrder, StopOrder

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
MOVE_MARKER = (0.55, 1.0, 0.45)
ATTACK_MOVE_MARKER = (1.0, 0.35, 0.25)
TITLE_INTERVAL = 0.5
PICK_HEIGHT = 0.55
"""Height of a unit's centre, for clicking on it."""
PICK_RADIUS = 0.6
"""How far from a unit's centre (in cells) a click still selects it."""
STRUCTURE_PICK_HEIGHT = 1.4
STRUCTURE_PICK_RADIUS = 1.2
MENU_MAP = "sky_bridge"
"""Scenery behind the start menu."""
MENU_DISTANCE = 34.0
MENU_DRIFT = 0.045
"""How fast the menu camera drifts along the map (radians of a slow back-and-forth per s)."""


class GameClient:
    def __init__(
        self,
        window: "Window",
        data: GameData,
        data_dir: Path,
        settings: Settings,
        settings_file: Path,
        join: tuple[str, int] | None = None,
    ) -> None:
        """join: connect to this server right away instead of waiting in the menu."""
        self.window = window
        self.data = data
        self.data_dir = data_dir
        self.settings_file = settings_file
        self.conn: Connection | None = None
        self.bindings = dict(DEFAULT_BINDINGS)
        self.ctx = moderngl.create_context()
        self.renderer = Renderer(self.ctx)
        self.renderer.unit_kinds = data.unit_kinds
        self.renderer.structure_kinds = frozenset(data.structures)
        self.atlas = UiAtlas(load_icons(data_dir))
        self.renderer.set_ui_atlas(self.atlas)
        heroes = [
            menu.HeroChoice(
                hero.id, hero.name, tuple((a, data.abilities[a].name) for a in hero.abilities)
            )
            for hero in (data.heroes[hero_id] for hero_id in data.hero_ids)
        ]
        self.menu = menu.MenuModel(settings, heroes)
        self.browser = ServerBrowser()
        self.paused = False
        self.camera = Camera()
        self.camera_locked = False
        self._in_game = False
        self.feedback = Feedback()
        self._centered_once = False
        self._menu_map = _menu_map(data_dir)
        self._menu_time = 0.0
        self._click: tuple[Vec2, float, tuple[float, float, float]] | None = None
        """Where the last move order went, when, and the marker's colour."""
        self._attack_move_armed = False
        """The attack-move key was pressed: the next left-click gives the order."""
        self._right_drag_moves = False
        self._last_move_sent = 0.0
        self._last_title = 0.0
        self._units: list[UnitView] = []

        glfw.set_key_callback(window, self._on_key)
        glfw.set_char_callback(window, self._on_char)
        glfw.set_mouse_button_callback(window, self._on_mouse_button)
        glfw.set_scroll_callback(window, self._on_scroll)
        glfw.set_framebuffer_size_callback(window, self._on_resize)
        self._on_resize(window, *glfw.get_framebuffer_size(window))
        self._show_menu()
        if join is not None:
            self._join(menu.Join(*join))

    def run(self) -> None:
        last = time.perf_counter()
        try:
            while not glfw.window_should_close(self.window):
                glfw.poll_events()
                now = time.perf_counter()
                dt, last = min(now - last, 0.1), now
                self._frame(now, dt)
                glfw.swap_buffers(self.window)
        finally:
            if self.conn is not None:
                self.conn.close()
            self.browser.close()
            save_settings(self.settings_file, self.menu.settings())

    def _frame(self, now: float, dt: float) -> None:
        conn = self.conn
        if conn is not None:
            conn.update(time.monotonic())
            if conn.error or conn.session.state is SessionState.CLOSED:
                reason = conn.error or conn.session.close_reason or "disconnected"
                self._leave_game()
                self.menu.show_error(_sentence(reason))
            elif conn.map is not None and not self._in_game:
                self._start_game(conn.map)
        if self._in_game and self.conn is not None:
            self.conn.session.snapshots.advance(dt)
            self._update(self.conn, now, dt)
        else:
            self.browser.update(time.monotonic())
            self.menu.servers = self.browser.servers()
            self._menu_frame(dt)

    # --- menu -----------------------------------------------------------------------------

    def _show_menu(self) -> None:
        self._in_game = False
        self.paused = False
        if self._menu_map is not None:
            self.renderer.set_map(self._menu_map)
        self.camera = Camera()
        self._on_resize(self.window, *glfw.get_framebuffer_size(self.window))
        glfw.set_window_title(self.window, "MOBA")

    def _menu_frame(self, dt: float) -> None:
        self._menu_time += dt
        if self._menu_map is not None:
            grid = self._menu_map.grid
            sway = math.sin(self._menu_time * MENU_DRIFT * 2 * math.pi)
            self.camera.target = Vec2(grid.width / 2 + sway * grid.width * 0.3, grid.height / 2)
            self.camera.distance = MENU_DISTANCE
        self.renderer.draw(self.camera, [], [], [], dt)
        w, h = glfw.get_framebuffer_size(self.window)
        painter = hud.Painter(self.atlas)
        self.menu.draw(painter, w, h, self._mouse_px(), time.perf_counter(), self.renderer.portrait)
        self.renderer.draw_ui(painter.rects, w, h)

    def _menu_action(self, action: menu.MenuAction | None) -> None:
        match action:
            case menu.Join():
                self._join(action)
            case menu.Cancel():
                self._leave_game()
                self.menu.status = ""
            case menu.Quit():
                glfw.set_window_should_close(self.window, True)
            case None:
                pass

    def _join(self, join: menu.Join) -> None:
        settings = self.menu.settings()
        self.menu.connecting = True
        self.menu.status, self.menu.status_is_error = (
            f"Connecting to {join.host}:{join.port}...",
            False,
        )
        try:
            self.conn = Connection(
                join.host, join.port, settings.name, self.data_dir, settings.hero, self.data
            )
        except OSError as e:
            self.menu.show_error(f"Cannot reach {join.host}: {e.strerror or e}")
            return
        save_settings(self.settings_file, settings)

    def _start_game(self, map_data: MapData) -> None:
        self.renderer.set_map(map_data)
        self._in_game = True
        self.paused = False
        self._centered_once = False
        self._click = None
        self._attack_move_armed = False
        self.camera = Camera()
        self.camera_locked = False
        self.feedback = Feedback()
        self._on_resize(self.window, *glfw.get_framebuffer_size(self.window))
        self.menu.connecting = False
        self.menu.status = ""

    def _leave_game(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        self.menu.connecting = False
        if self._in_game:
            self._show_menu()

    @property
    def _live(self) -> Connection:
        """The connection of the game being played (only call these methods in a game)."""
        assert self.conn is not None
        return self.conn

    def _mouse_px(self) -> tuple[float, float]:
        """Cursor position in framebuffer pixels (what the UI is laid out in)."""
        w, h = glfw.get_framebuffer_size(self.window)
        win_w, win_h = glfw.get_window_size(self.window)
        mx, my = glfw.get_cursor_pos(self.window)
        if win_w and win_h:
            mx, my = mx * w / win_w, my * h / win_h
        return mx, my

    # --- per frame ------------------------------------------------------------------------

    def _update(self, conn: Connection, now: float, dt: float) -> None:
        snapshots = conn.session.snapshots
        self._units = snapshots.units()
        me = self._me()
        if me is not None and not self._centered_once:
            self.camera.target = me.pos
            self._centered_once = True

        follow = self.camera_locked or self._held(Action.CAMERA_CENTER)
        if follow and me is not None and not me.dead:
            self.camera.target = me.pos
        elif not self.paused:
            self._pan_camera(dt)

        right_held = glfw.get_mouse_button(self.window, glfw.MOUSE_BUTTON_RIGHT) == glfw.PRESS
        if (
            right_held
            and not self.paused
            and self._right_drag_moves
            and now - self._last_move_sent >= REPEAT_MOVE_INTERVAL
        ):
            self._move_to_cursor(now)

        self.feedback.update(self._units, now, dt)
        self.renderer.flash = self.feedback.flashes(now)
        self.renderer.highlight = None if self.paused else self._highlight()

        decals: list[Decal] = []
        if me is not None and not me.dead:
            decals.append(Decal(me.pos.x, me.pos.y, 0.6, team_color(me.team), 1.0, 0.22))
        if self._click is not None:
            pos, at, color = self._click
            age = (now - at) / CLICK_MARKER_TIME
            if age < 1.0:
                radius = 0.45 - 0.25 * age
                decals.append(Decal(pos.x, pos.y, radius, color, 1.0 - age, 0.3))
        if self._attack_move_armed and not self.paused:
            decals += hud.attack_move_decals(me, self._cursor_ground_point(), conn.data)
        decals += hud.turret_ranges(self._units, me, conn.data)
        decals += hud.status_decals(self._units)
        decals += hud.event_decals(snapshots.events())

        self.renderer.powerups = []
        for pu in snapshots.powerups():
            powerup = conn.data.powerups.get(conn.data.powerup_ids[pu.kind])
            if powerup is not None:
                r, g, b, _ = hud.hex_color(powerup.color)
                self.renderer.powerups.append((pu.pos, (r, g, b)))
                decals.append(Decal(pu.pos.x, pu.pos.y, 0.55, (r, g, b), 0.5, 0.08, 0.3))
        self.renderer.draw(self.camera, self._units, snapshots.projectiles(), decals, dt)
        self._draw_hud(conn)
        if now - self._last_title >= TITLE_INTERVAL:
            self._last_title = now
            self._update_title()

    def _draw_hud(self, conn: Connection) -> None:
        w, h = glfw.get_framebuffer_size(self.window)
        mx, my = self._mouse_px()
        session = conn.session
        latest = session.snapshots.latest
        accept = session.accept
        state = hud.HudInput(
            width=w,
            height=h,
            data=conn.data,
            camera=self.camera,
            units=self._units,
            me=latest.me if latest else None,
            my_unit=conn.my_unit_id,
            my_player=accept.player_id if accept else None,
            tick=latest.tick if latest else 0,
            tick_rate=accept.tick_rate if accept else 30,
            scoreboard=session.scoreboard,
            teams=conn.map.teams if conn.map else 0,
            key_labels=tuple(key_label(self.bindings[a]) for a in ABILITY_ACTIONS),
            mouse=(-1.0, -1.0) if self.paused else (mx, my),
            show_scoreboard=self._held(Action.SCOREBOARD) and not self.paused,
            height_of=lambda u: self.renderer.unit_height(u.id, u.pos),
            portrait=self.renderer.portrait,
            feedback=self.feedback,
            now=time.perf_counter(),
            ping_ms=session.ping_ms,
            silent_for=time.monotonic() - session.last_heard,
        )
        rects = hud.build_hud(state, self.atlas)
        if self.paused:
            painter = hud.Painter(self.atlas)
            menu.draw_pause(painter, w, h, (mx, my))
            rects += painter.rects
        self.renderer.draw_ui(rects, w, h)

    def _me(self) -> UnitView | None:
        return next((u for u in self._units if u.id == self._live.my_unit_id), None)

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
            if self._live.map is not None:
                bounds = (float(self._live.map.grid.width), float(self._live.map.grid.height))
            self.camera.pan(dx * speed, dy * speed, bounds)

    # --- orders ---------------------------------------------------------------------------

    def _right_click(self, now: float) -> None:
        self._attack_move_armed = False
        enemy = self._enemy_under_cursor()
        if enemy is not None:
            self._right_drag_moves = False
            self._live.order(AttackOrder(enemy.id))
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
            self._live.order(MoveOrder(target))
        self._click = (target, now, MOVE_MARKER)

    def _attack_move_click(self, now: float) -> None:
        """The left-click after the attack-move key: on an enemy, attack it; else walk to the
        point and fight on the way."""
        self._attack_move_armed = False
        self._right_drag_moves = False
        enemy = self._enemy_under_cursor()
        if enemy is not None:
            self._live.order(AttackOrder(enemy.id))
            self._click = None
            return
        target = self._cursor_ground_point()
        if target is not None:
            self._live.order(AttackMoveOrder(target))
            self._click = (target, now, ATTACK_MOVE_MARKER)

    def _cast(self, slot: int) -> None:
        target = self._cursor_ground_point()
        if target is not None:
            self._live.order(CastOrder(slot, target))

    def _highlight(self) -> tuple[int, tuple[float, float, float]] | None:
        """The unit under the cursor gets a rim: red for an enemy (what a right-click would
        attack, so it always wins), else blue for a teammate."""
        enemy = self._enemy_under_cursor()
        if enemy is not None:
            return enemy.id, hud.ENEMY_HEALTH[:3]
        ally = self._unit_under_cursor(allies=True)
        return (ally.id, hud.ALLY_HEALTH[:3]) if ally is not None else None

    def _enemy_under_cursor(self) -> UnitView | None:
        return self._unit_under_cursor(allies=False)

    def _unit_under_cursor(self, allies: bool) -> UnitView | None:
        """The enemy (or teammate) whose hitbox the cursor is over; never yourself."""
        mx, my = glfw.get_cursor_pos(self.window)
        w, h = glfw.get_window_size(self.window)
        me = self._me()
        best: tuple[float, UnitView] | None = None
        for u in self._units:
            if u.dead or u.id == self._live.my_unit_id:
                continue
            if (me is not None and u.team == me.team) != allies:
                continue
            structure = hud.is_structure(u, self._live.data)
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
        status = self._live.status_text()
        latest = self._live.session.snapshots.latest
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

    def _on_key(self, _window: "Window", key: int, _scancode: int, action: int, mods: int) -> None:
        if action == glfw.PRESS and key == self.bindings[Action.FULLSCREEN]:
            self._toggle_fullscreen()
        elif not self._in_game:
            if action in (glfw.PRESS, glfw.REPEAT):
                self._menu_key(key, mods)
        elif action == glfw.PRESS:
            if key == self.bindings[Action.QUIT] and self._attack_move_armed:
                self._attack_move_armed = False  # Esc first cancels a pending attack-move
            elif key == self.bindings[Action.QUIT]:
                self.paused = not self.paused
            elif not self.paused:
                self._game_key(key)

    def _menu_key(self, key: int, mods: int) -> None:
        if key == glfw.KEY_V and mods & glfw.MOD_CONTROL:
            # bytes, or None with no text on the clipboard, despite what the stubs say
            clip = cast("object", glfw.get_clipboard_string(self.window))
            text = clip.decode(errors="ignore") if isinstance(clip, bytes) else clip
            if isinstance(text, str):  # None when the clipboard holds no text
                self.menu.type_text(text)
        else:
            self._menu_action(self.menu.key(key, mods))

    def _game_key(self, key: int) -> None:
        for slot, ability_action in enumerate(ABILITY_ACTIONS):
            if key == self.bindings[ability_action]:
                self._attack_move_armed = False
                self._cast(slot)
                return
        if key == self.bindings[Action.CAMERA_LOCK]:
            self.camera_locked = not self.camera_locked
        elif key == self.bindings[Action.ATTACK_MOVE]:
            self._attack_move_armed = True
        elif key == self.bindings[Action.STOP]:
            self._attack_move_armed = False
            self._live.order(StopOrder())
            self._click = None

    def _on_char(self, _window: "Window", codepoint: int) -> None:
        if not self._in_game:
            self.menu.type_text(chr(codepoint))

    def _toggle_fullscreen(self) -> None:
        set_fullscreen(self.window, not is_fullscreen(self.window))

    def _on_mouse_button(self, _window: "Window", button: int, action: int, _mods: int) -> None:
        if action != glfw.PRESS:
            return
        w, h = glfw.get_framebuffer_size(self.window)
        mx, my = self._mouse_px()
        if not self._in_game:
            if button == glfw.MOUSE_BUTTON_LEFT:
                self._menu_action(self.menu.click(mx, my, w, h, time.perf_counter()))
        elif self.paused:
            if button == glfw.MOUSE_BUTTON_LEFT:
                self._pause_choice(menu.pause_click(mx, my, w, h))
        elif button == glfw.MOUSE_BUTTON_RIGHT:
            self._right_click(time.perf_counter())
        elif button == glfw.MOUSE_BUTTON_LEFT and self._attack_move_armed:
            self._attack_move_click(time.perf_counter())

    def _pause_choice(self, choice: menu.PauseChoice | None) -> None:
        match choice:
            case menu.PauseChoice.RESUME:
                self.paused = False
            case menu.PauseChoice.LEAVE:
                self._leave_game()
            case menu.PauseChoice.QUIT:
                glfw.set_window_should_close(self.window, True)
            case None:
                pass

    def _on_scroll(self, _window: "Window", _dx: float, dy: float) -> None:
        if self._in_game and not self.paused:
            self.camera.zoom(dy)

    def _on_resize(self, _window: "Window", width: int, height: int) -> None:
        if width > 0 and height > 0:
            self.ctx.viewport = (0, 0, width, height)
            self.camera.aspect = width / height


def _menu_map(data_dir: Path) -> MapData | None:
    """The map shown behind the menu; any map will do if the usual one is missing."""
    candidates = [map_file(data_dir, MENU_MAP), *sorted((data_dir / "maps").glob("*.toml"))]
    for path in candidates:
        try:
            return load_map(path)
        except (MapError, DataError, OSError):
            continue
    return None


def _sentence(reason: str) -> str:
    text = reason.removeprefix("ERROR: ").strip()
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", ")")) else ".")


# --- full screen ---------------------------------------------------------------------------
# Borderless: a plain window without a frame, covering the monitor. It looks like exclusive
# full screen, but Windows treats it as a normal window, so alt-tab and other monitors work.


def is_fullscreen(window: "Window") -> bool:
    return not glfw.get_window_attrib(window, glfw.DECORATED)


def set_fullscreen(window: "Window", fullscreen: bool) -> None:
    """Borderless over the primary monitor, or a framed window centred on it."""
    monitor = glfw.get_primary_monitor()
    mode = glfw.get_video_mode(monitor)
    mx, my = glfw.get_monitor_pos(monitor)
    if fullscreen:
        glfw.set_window_attrib(window, glfw.DECORATED, False)
        glfw.set_window_pos(window, mx, my)
        glfw.set_window_size(window, mode.size.width, mode.size.height)
    else:
        glfw.set_window_attrib(window, glfw.DECORATED, True)
        w, h = WINDOW_SIZE
        glfw.set_window_size(window, w, h)
        glfw.set_window_pos(
            window, mx + (mode.size.width - w) // 2, my + (mode.size.height - h) // 2
        )
