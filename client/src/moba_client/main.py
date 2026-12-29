"""3D client entry point: `uv run moba-client`.

It opens on the start menu. The options are shortcuts: they fill the menu in, and
--host joins that server straight away.
"""

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

import glfw

from moba_client.game import WINDOW_SIZE, GameClient
from moba_client.settings import load_settings, settings_path
from moba_shared.constants import DEFAULT_PORT
from moba_shared.data_reader import DataError
from moba_shared.game_data import load_game_data

if TYPE_CHECKING:  # this name only exists in glfw's type stubs
    from glfw import _GLFWwindowPointerT as Window  # pyright: ignore[reportPrivateUsage]


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA client")
    parser.add_argument("--host", help="join this server right away, skipping the menu")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--name", help="player name (remembered)")
    parser.add_argument("--hero", help="hero id, the file name in data/heroes (remembered)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--settings", type=Path, default=None, help="settings file to use")
    parser.add_argument("--windowed", action="store_true", help="start in a window (F11 toggles)")
    args = parser.parse_args()

    try:
        data = load_game_data(args.data_dir)
    except (DataError, OSError) as e:
        raise SystemExit(f"Cannot load game data from {args.data_dir}: {e}") from e
    settings_file: Path = args.settings or settings_path()
    settings = load_settings(settings_file)
    if args.name:
        settings.name = args.name
    if args.hero:
        settings.hero = args.hero
    join = None
    if args.host:
        join = (args.host, args.port)
        settings.address = args.host if args.port == DEFAULT_PORT else f"{args.host}:{args.port}"

    if not glfw.init():
        raise SystemExit("Could not initialise GLFW")
    try:
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, True)
        glfw.window_hint(glfw.SAMPLES, 4)
        window = create_window(fullscreen=not args.windowed)
        if not window:
            raise SystemExit("Could not create a window (OpenGL 3.3 required)")
        glfw.make_context_current(window)
        glfw.swap_interval(1)
        GameClient(window, data, args.data_dir, settings, settings_file, join).run()
    finally:
        glfw.terminate()


def create_window(fullscreen: bool) -> "Window | None":
    """Full screen at the monitor's own resolution and refresh rate, or a 1280x720 window."""
    monitor = glfw.get_primary_monitor() if fullscreen else None
    if monitor is None:
        return glfw.create_window(WINDOW_SIZE[0], WINDOW_SIZE[1], "MOBA", None, None)
    mode = glfw.get_video_mode(monitor)
    glfw.window_hint(glfw.REFRESH_RATE, mode.refresh_rate)  # same mode as the desktop:
    glfw.window_hint(glfw.AUTO_ICONIFY, False)  # no flicker, and alt-tab stays smooth
    return glfw.create_window(mode.size.width, mode.size.height, "MOBA", monitor, None)


if __name__ == "__main__":
    main()
