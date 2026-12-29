"""3D client entry point: `uv run moba-client`."""

import argparse
from pathlib import Path

import glfw

from moba_client.connection import Connection
from moba_client.game import GameClient
from moba_shared.constants import DEFAULT_PORT


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--name", default="")
    parser.add_argument("--hero", default="yusuf", help="hero id (file name in data/heroes)")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    if not glfw.init():
        raise SystemExit("Could not initialise GLFW")
    try:
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        glfw.window_hint(glfw.OPENGL_FORWARD_COMPAT, True)
        glfw.window_hint(glfw.SAMPLES, 4)
        window = glfw.create_window(1280, 720, "MOBA", None, None)
        if not window:
            raise SystemExit("Could not create a window (OpenGL 3.3 required)")
        glfw.make_context_current(window)
        glfw.swap_interval(1)
        conn = Connection(args.host, args.port, args.name, args.data_dir, args.hero)
        GameClient(window, conn).run()
    finally:
        glfw.terminate()


if __name__ == "__main__":
    main()
