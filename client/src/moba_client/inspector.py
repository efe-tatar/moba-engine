"""Model inspector: `uv run moba-inspect`.

Shows heroes, structures (and their wrecks), props, projectiles and whole maps with the
game's own renderer, on an orbiting camera, and plays every animation on the models.

    left drag      orbit              Left / Right    previous / next subject
    right drag     pan                Up / Down       previous / next category
    wheel          zoom               1-6 or Tab      pick an animation
    Space          pause / play       , .             step a frame (paused)
    [ ]            slower / faster    T               next team colour
    O              turntable          R               reset the view
    H              hide the help      F11             full screen      Esc  quit
"""

import argparse
import math
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import glfw
import moderngl
from pyglm import glm

from moba_client import hud
from moba_client.game import WINDOW_SIZE, is_fullscreen, set_fullscreen
from moba_client.icons import load_icons
from moba_client.interpolation import ProjectileView, UnitView
from moba_client.render.animation import CLIPS, Clip, frame_at
from moba_client.render.camera import FOV, Camera
from moba_client.render.hero_model import Frame, Part, model_for
from moba_client.render.renderer import PROJECTILE_LOOKS, TEAM_COLORS, Rect, Renderer
from moba_client.render.rig import PROTOTYPES, Rig, highest_point, pose_rig, rig_for
from moba_client.render.rig_animation import RIG_CLIPS, RigClip
from moba_client.render.ui_atlas import UiAtlas
from moba_shared.data_reader import DataError
from moba_shared.effects import Visual
from moba_shared.game_data import GameData, load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapData, MapError, load_map, parse_map

if TYPE_CHECKING:  # this name only exists in glfw's type stubs
    from glfw import _GLFWwindowPointerT as Window  # pyright: ignore[reportPrivateUsage]

UNIT_ID = 1
CLIP_PAUSE = 0.6
"""Seconds a one-shot clip waits at rest before it plays again."""
STAGE_SIZE = 7
"""Floor cells across the little island models stand on."""
FRAME_STEP = 1 / 30
SPEEDS = (0.1, 0.25, 0.5, 1.0, 1.5, 2.0)
TURNTABLE_SPEED = 0.45
"""Radians per second."""
MIN_DISTANCE, MAX_DISTANCE = 1.2, 140.0
ORBIT_SPEED = 0.008
"""Radians per pixel of mouse drag."""
PROPS = (
    ("Lantern", "L", 1.0, 5.0),
    ("Brazier", "H", 1.0, 6.0),
    ("Barrel", "b", 0.4, 3.5),
    ("Mast", "M", 3.2, 14.0),
    ("Ship's wheel", "W", 0.7, 3.5),
    ("Bowsprit", "S", 0.6, 6.0),
    ("Banner", "0", 1.6, 5.5),
    ("Half step", "s", 0.2, 4.0),
    ("Support pillar", "P", -2.0, 12.0),
    ("Rock spire", "R", -3.0, 12.0),
)
"""(name, decor character, height to look at, camera distance)."""


@dataclass(frozen=True, slots=True)
class Subject:
    category: str
    name: str
    stage: MapData
    """The map drawn around it (a small island, or the map itself)."""
    focus: glm.vec3
    distance: float
    """Camera distance that frames it."""
    kind: str | None = None
    """Model to show (a hero or structure id); None with `unit` = the fallback humanoid."""
    unit: bool = False
    wreck: bool = False
    visual: int | None = None
    """A projectile look to show."""
    animated: bool = False
    """Plays the animations (heroes; structures never move)."""
    rig: Rig | None = None
    """A jointed model, shown instead of `kind`'s box model and played with the rig clips."""
    old: bool = False
    """Shows `kind`'s old box model even if it has a rig now."""


def stage(decor: str = ".", material: str = "c") -> MapData:
    """A small floating island: STAGE_SIZE floor cells across, the sky around it.

    The decor character goes in the middle; a support pillar goes on the edge, a rock spire
    just off it (in the void, where they belong).
    """
    n = STAGE_SIZE + 2
    mid = n // 2
    layout = [["~"] + ["."] * STAGE_SIZE + ["~"] for _ in range(STAGE_SIZE)]
    layout = [["~"] * n, *layout, ["~"] * n]
    props = [["."] * n for _ in range(n)]
    spot = {"P": (mid, 1), "R": (mid, 0)}.get(decor, (mid, mid))
    props[spot[1]][spot[0]] = decor
    materials = [[material if ch == "." else "." for ch in row] for row in layout]

    def block(rows: list[list[str]]) -> str:
        return '"""\n' + "\n".join("".join(r) for r in rows) + '\n"""'

    text = (
        f'name = "Stage"\nlayout = {block(layout)}\n'
        f"materials = {block(materials)}\ndecor = {block(props)}\n"
    )
    return parse_map(text)


def _height(kind: str | None) -> float:
    parts = model_for(kind)
    return max(p.center[1] + p.size[1] / 2 for p in parts)


def build_subjects(data: GameData, data_dir: Path) -> list[Subject]:
    """Everything there is to look at, by category."""
    island = stage()
    mid = (STAGE_SIZE + 2) / 2

    def unit(category: str, name: str, kind: str | None, wreck: bool = False) -> Subject:
        top = _height(kind)
        focus = glm.vec3(mid, top * 0.5, mid)
        distance = 2.2 + top * 2.6
        animated = category in ("Heroes", "Dummies", "Minions")
        return Subject(
            category, name, island, focus, distance, kind, True, wreck, animated=animated
        )

    def rigged(category: str, name: str, rig: Rig, kind: str | None = None) -> Subject:
        top = highest_point(rig)
        focus = glm.vec3(mid, top * 0.5, mid)
        distance = 2.2 + top * 2.6
        return Subject(category, name, island, focus, distance, kind, True, animated=True, rig=rig)

    subjects: list[Subject] = []
    for h in data.hero_ids:
        rig = rig_for(h)
        name = data.heroes[h].name
        subjects.append(rigged("Heroes", name, rig, h) if rig else unit("Heroes", name, h))
    subjects.append(unit("Heroes", "Fallback humanoid", None))
    subjects += [rigged("Rigs", rig.name, rig) for rig in PROTOTYPES]
    for h in data.hero_ids:  # every hero's box model, kept to look at
        old = unit("Heroes", data.heroes[h].name, h)
        subjects.append(replace(old, category="Old models", old=True))
    for s in sorted(data.structures):
        name = data.structures[s].name
        subjects.append(unit("Structures", name, s))
        subjects.append(unit("Structures", f"{name} (wreck)", s, wreck=True))
    for m in sorted(data.minions):
        subjects.append(unit("Minions", data.minions[m].name, m))
    for d in sorted(data.dummies):
        subjects.append(unit("Dummies", data.dummies[d].name, d))
    for name, decor, look_y, distance in PROPS:
        subjects.append(Subject("Props", name, stage(decor), glm.vec3(mid, look_y, mid), distance))
    for visual in (*PROJECTILE_LOOKS, Visual.ORB):
        name = Visual(visual).name.replace("_", " ").capitalize()
        focus = glm.vec3(mid, 0.8, mid)
        subjects.append(Subject("Projectiles", name, island, focus, 3.0, visual=int(visual)))
    for path in sorted((data_dir / "maps").glob("*.toml")):
        try:
            m = load_map(path)
        except MapError:
            continue  # a broken map shows up in the game's own error instead
        w, h = m.grid.width, m.grid.height
        focus = glm.vec3(w / 2, 0.0, h / 2)
        subjects.append(Subject("Maps", m.name, m, focus, max(w, h) * 1.35))
    return subjects


class OrbitCamera(Camera):
    """Looks at a point in space from any angle (the game's camera only looks one way)."""

    def __init__(self) -> None:
        super().__init__()
        self.focus = glm.vec3(0.0)
        self.yaw = 0.7
        self.pitch = 0.45
        """Radians above the horizon."""

    def eye(self) -> glm.vec3:
        c = math.cos(self.pitch)
        offset = glm.vec3(c * math.sin(self.yaw), math.sin(self.pitch), c * math.cos(self.yaw))
        return self.focus + offset * self.distance

    def view_proj(self) -> glm.mat4:
        view = glm.lookAt(self.eye(), self.focus, glm.vec3(0.0, 1.0, 0.0))
        near = max(0.05, self.distance * 0.02)
        return glm.perspective(FOV, self.aspect, near, self.distance * 6 + 60.0) * view

    def orbit(self, dx: float, dy: float) -> None:
        self.yaw -= dx * ORBIT_SPEED
        self.pitch = min(max(self.pitch + dy * ORBIT_SPEED, -0.2), math.radians(89))

    def zoom(self, steps: float) -> None:
        self.distance = min(MAX_DISTANCE, max(MIN_DISTANCE, self.distance * 0.88**steps))

    def drag(self, dx: float, dy: float, height_px: int) -> None:
        """Moves the focus so the point under the cursor follows it."""
        per_pixel = 2 * self.distance * math.tan(FOV / 2) / max(height_px, 1)
        forward = glm.normalize(self.focus - self.eye())
        right = glm.normalize(glm.cross(forward, glm.vec3(0.0, 1.0, 0.0)))
        up = glm.cross(right, forward)
        self.focus += (-right * dx + up * dy) * per_pixel


class InspectorModel:
    """What is shown and how it plays; knows nothing about windows or OpenGL."""

    def __init__(self, subjects: list[Subject]) -> None:
        if not subjects:
            raise ValueError("nothing to inspect")
        self.subjects = subjects
        self.index = 0
        self.clip_index = 0
        self.time = 0.0
        self.playing = True
        self.speed_index = SPEEDS.index(1.0)
        self.team = 0
        self.turntable = False
        self.help = True

    @property
    def subject(self) -> Subject:
        return self.subjects[self.index]

    @property
    def clips(self) -> tuple[Clip, ...] | tuple[RigClip, ...]:
        return RIG_CLIPS if self.subject.rig is not None else CLIPS

    @property
    def clip(self) -> Clip | RigClip:
        return self.clips[self.clip_index % len(self.clips)]

    @property
    def speed(self) -> float:
        return SPEEDS[self.speed_index]

    def step_subject(self, step: int) -> None:
        self.index = (self.index + step) % len(self.subjects)

    def step_category(self, step: int) -> None:
        """First subject of the next (or previous) category."""
        categories = list(dict.fromkeys(s.category for s in self.subjects))
        current = categories.index(self.subject.category)
        target = categories[(current + step) % len(categories)]
        self.index = next(i for i, s in enumerate(self.subjects) if s.category == target)

    def pick_clip(self, index: int) -> None:
        self.clip_index = index % len(self.clips)
        self.time = 0.0

    def step_speed(self, step: int) -> None:
        self.speed_index = min(max(self.speed_index + step, 0), len(SPEEDS) - 1)

    def step_frame(self, step: int) -> None:
        self.playing = False
        self.time = max(0.0, self.time + step * FRAME_STEP)

    def update(self, dt: float) -> None:
        if self.playing:
            self.time += dt * self.speed

    def frame(self) -> Frame | None:
        c = self.clip
        if not self.subject.animated or not isinstance(c, Clip):
            return None
        return frame_at(c, model_for(self.subject.kind), self.time)

    def posed(self, pos: Vec2, y: float) -> tuple[tuple[Part, ...], list[glm.mat4]] | None:
        """A rig subject's boxes and their matrices, standing at `pos`."""
        rig, c = self.subject.rig, self.clip
        if rig is None or not isinstance(c, RigClip):
            return None
        period = c.duration if c.loop else c.duration + CLIP_PAUSE
        pose = c.play(rig, self.time % period)
        return rig.parts, pose_rig(rig, pose, pos.x, pos.y, 0.0, y)

    def find(self, name: str) -> bool:
        """Show the first subject whose name or category starts with `name` (any case)."""
        name = name.lower()
        for i, s in enumerate(self.subjects):
            if s.name.lower().startswith(name) or s.category.lower().startswith(name):
                self.index = i
                return True
        return False

    def status(self) -> list[str]:
        s = self.subject
        same = [x for x in self.subjects if x.category == s.category]
        lines = [f"{s.category.upper()}  {same.index(s) + 1}/{len(same)}   < {s.name} >"]
        if s.rig is not None:
            lines.append(f"Rig: {len(s.rig.bones)} bones, {len(s.rig.boxes)} boxes")
        elif s.unit:
            parts = model_for(s.kind)
            lines.append(f"Model: {s.kind or 'humanoid'}, {len(parts)} parts")
        if s.animated or s.rig is not None:
            state = "playing" if self.playing else "paused"
            names = "  ".join(
                f"[{c.name}]" if i == self.clip_index % len(self.clips) else c.name
                for i, c in enumerate(self.clips)
            )
            lines.append(names)
            lines.append(f"t = {self.time:5.2f} s   speed {self.speed:g}x   {state}")
        if s.category == "Maps":
            m = s.stage
            lines.append(
                f"{m.grid.width} x {m.grid.height} cells, {len(m.spawns)} spawns, "
                f"{m.teams or 'free-for-all'} teams, {m.look.void}"
            )
        return lines


HELP = (
    "Left drag: orbit   Right drag: pan   Wheel: zoom   R: reset view   O: turntable",
    "Left/Right: subject   Up/Down: category   1-6 or Tab: animation",
    "Space: pause   , .: step frame   [ ]: speed   T: team colour   H: help   Esc: quit",
)


class Inspector:
    def __init__(self, window: "Window", data: GameData, data_dir: Path) -> None:
        self.window = window
        self.ctx = moderngl.create_context()
        self.renderer = Renderer(self.ctx)
        self.renderer.unit_kinds = data.unit_kinds
        self.renderer.structure_kinds = frozenset(data.structures)
        self.atlas = UiAtlas(load_icons(data_dir))
        self.renderer.set_ui_atlas(self.atlas)
        self.data = data
        self.model = InspectorModel(build_subjects(data, data_dir))
        self.camera = OrbitCamera()
        self._stage: MapData | None = None
        self._drag: tuple[int, float, float] | None = None
        glfw.set_key_callback(window, self._on_key)
        glfw.set_mouse_button_callback(window, self._on_mouse_button)
        glfw.set_cursor_pos_callback(window, self._on_cursor)
        glfw.set_scroll_callback(window, self._on_scroll)
        self.show()

    def run(self) -> None:
        last = time.perf_counter()
        while not glfw.window_should_close(self.window):
            glfw.poll_events()
            now = time.perf_counter()
            dt, last = min(now - last, 0.1), now
            self.frame(dt)
            glfw.swap_buffers(self.window)

    def frame(self, dt: float) -> None:
        model = self.model
        model.update(dt)
        if model.turntable:
            self.camera.yaw += dt * TURNTABLE_SPEED
        w, h = glfw.get_framebuffer_size(self.window)
        if w == 0 or h == 0:
            return  # minimised
        self.camera.aspect = w / h
        self.ctx.viewport = (0, 0, w, h)
        units, projectiles = self._scene()
        frame = model.frame()
        self.renderer.frames = {UNIT_ID: frame} if frame is not None else {}
        mid = Vec2(model.subject.focus.x, model.subject.focus.z)
        posed = model.posed(mid, self.renderer.unit_height(UNIT_ID, mid))
        self.renderer.posed = {UNIT_ID: posed} if posed is not None else {}
        self.renderer.use_rigs = not model.subject.old
        self.renderer.draw(self.camera, units, projectiles, [], dt)
        self.renderer.draw_ui(self._overlay(w, h), w, h)

    def show(self) -> None:
        """Set the scene up for the current subject and frame it."""
        s = self.model.subject
        if s.stage is not self._stage:
            self.renderer.set_map(s.stage)
            self._stage = s.stage
        self.reset_view()
        glfw.set_window_title(self.window, f"MOBA inspector - {s.category}: {s.name}")

    def reset_view(self) -> None:
        s = self.model.subject
        self.camera.focus = glm.vec3(s.focus)
        self.camera.distance = s.distance
        self.camera.yaw, self.camera.pitch = 0.7, (0.95 if s.category == "Maps" else 0.45)

    def _scene(self) -> tuple[list[UnitView], list[ProjectileView]]:
        s = self.model.subject
        mid = Vec2(s.focus.x, s.focus.z)
        if s.unit:
            kinds = self.renderer.unit_kinds
            kind = kinds.index(s.kind) + 1 if s.kind in kinds else 0
            return [UnitView(UNIT_ID, self.model.team, mid, 0.0, kind, dead=s.wreck)], []
        if s.visual is not None:
            return [], [ProjectileView(2, 0, s.visual, mid)]
        return [], []

    def _overlay(self, w: int, h: int) -> list[Rect]:
        p = hud.Painter(self.atlas)
        scale = 2 if h < 1000 else 3
        line = 11 * scale
        y = 12.0
        for i, text in enumerate(self.model.status()):
            p.text(text, 14, y, scale + (1 if i == 0 else 0), hud.TEXT)
            y += line + (scale * 4 if i == 0 else 0)
        if self.model.help:
            y = h - 14 - line * len(HELP)
            for text in HELP:
                p.text(text, 14, y, scale, hud.DIM)
                y += line
        return p.rects

    # --- input ----------------------------------------------------------------------------

    def _on_key(self, window: "Window", key: int, _scancode: int, action: int, mods: int) -> None:
        if action not in (glfw.PRESS, glfw.REPEAT):
            return
        model = self.model
        shift = bool(mods & glfw.MOD_SHIFT)
        before = model.index
        match key:
            case glfw.KEY_ESCAPE:
                glfw.set_window_should_close(window, True)
            case glfw.KEY_RIGHT | glfw.KEY_LEFT:
                model.step_subject(1 if key == glfw.KEY_RIGHT else -1)
            case glfw.KEY_DOWN | glfw.KEY_UP:
                model.step_category(1 if key == glfw.KEY_DOWN else -1)
            case glfw.KEY_TAB:
                model.pick_clip(model.clip_index + (-1 if shift else 1))
            case k if glfw.KEY_1 <= k < glfw.KEY_1 + len(model.clips):
                model.pick_clip(k - glfw.KEY_1)
            case glfw.KEY_SPACE:
                model.playing = not model.playing
            case glfw.KEY_COMMA | glfw.KEY_PERIOD:
                model.step_frame(1 if key == glfw.KEY_PERIOD else -1)
            case glfw.KEY_LEFT_BRACKET | glfw.KEY_RIGHT_BRACKET:
                model.step_speed(1 if key == glfw.KEY_RIGHT_BRACKET else -1)
            case _:
                self._on_toggle_key(key)
        if model.index != before:
            self.show()

    def _on_toggle_key(self, key: int) -> None:
        model = self.model
        match key:
            case glfw.KEY_T:
                model.team = (model.team + 1) % len(TEAM_COLORS)
            case glfw.KEY_O:
                model.turntable = not model.turntable
            case glfw.KEY_R:
                self.reset_view()
            case glfw.KEY_H:
                model.help = not model.help
            case glfw.KEY_F11:
                set_fullscreen(self.window, not is_fullscreen(self.window))
            case _:
                pass

    def _on_mouse_button(self, window: "Window", button: int, action: int, _mods: int) -> None:
        if action == glfw.PRESS:
            x, y = glfw.get_cursor_pos(window)
            self._drag = (button, x, y)
        elif self._drag is not None and self._drag[0] == button:
            self._drag = None

    def _on_cursor(self, window: "Window", x: float, y: float) -> None:
        if self._drag is None:
            return
        button, lx, ly = self._drag
        self._drag = (button, x, y)
        if button == glfw.MOUSE_BUTTON_LEFT:
            self.camera.orbit(x - lx, y - ly)
        else:
            self.camera.drag(x - lx, y - ly, glfw.get_framebuffer_size(window)[1])

    def _on_scroll(self, _window: "Window", _dx: float, dy: float) -> None:
        self.camera.zoom(dy)


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA model inspector")
    parser.add_argument("subject", nargs="?", help="start on this subject or category")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()
    try:
        data = load_game_data(args.data_dir)
    except (DataError, OSError) as e:
        raise SystemExit(f"Cannot load game data from {args.data_dir}: {e}") from e
    if not glfw.init():
        raise SystemExit("Could not initialise GLFW")
    try:
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, True)
        glfw.window_hint(glfw.SAMPLES, 4)
        window = glfw.create_window(*WINDOW_SIZE, "MOBA inspector", None, None)
        if not window:
            raise SystemExit("Could not create a window (OpenGL 3.3 required)")
        glfw.make_context_current(window)
        glfw.swap_interval(1)
        inspector = Inspector(window, data, args.data_dir)
        if args.subject and not inspector.model.find(args.subject):
            raise SystemExit(f"Nothing called {args.subject!r} to inspect")
        inspector.show()
        inspector.run()
    finally:
        glfw.terminate()


if __name__ == "__main__":
    main()
