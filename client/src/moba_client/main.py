"""3D client entry point: `uv run moba-client`."""

import argparse
from pathlib import Path
from typing import TYPE_CHECKING

import glfw

from moba_client.connection import Connection
from moba_client.game import WINDOW_SIZE, GameClient
from moba_shared.constants import DEFAULT_PORT

if TYPE_CHECKING:  # this name only exists in glfw's type stubs
    from glfw import _GLFWwindowPointerT as Window  # pyright: ignore[reportPrivateUsage]


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--name", default="")
    parser.add_argument("--hero", default="yusuf", help="hero id (file name in data/heroes)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--windowed", action="store_true", help="start in a window (F11 toggles)")
    args = parser.parse_args()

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
        conn = Connection(args.host, args.port, args.name, args.data_dir, args.hero)
        GameClient(window, conn).run()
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
