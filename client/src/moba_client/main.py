"""Client entry point: `uv run moba-client`.

For now: opens an OpenGL window to check that glfw and moderngl work, and shows in the
title which keys the ability slots map to on the current keyboard layout.
"""

import glfw
import moderngl

# Ability slots are bound by physical key position: GLFW key codes name the key at that
# position on a US layout, whatever the user's layout is.
ABILITY_KEYS = (glfw.KEY_Q, glfw.KEY_W, glfw.KEY_E, glfw.KEY_R)


def key_label(key: int) -> str:
    """What this physical key is labelled on the user's keyboard layout."""
    name = glfw.get_key_name(key, 0)
    return name.upper() if name else "?"


def main() -> None:
    if not glfw.init():
        raise SystemExit("Could not initialise GLFW")
    try:
        glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
        glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
        glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
        window = glfw.create_window(1280, 720, "MOBA", None, None)
        if not window:
            raise SystemExit("Could not create window (OpenGL 3.3 required)")
        glfw.make_context_current(window)
        glfw.swap_interval(1)

        ctx = moderngl.create_context()
        labels = " ".join(key_label(k) for k in ABILITY_KEYS)
        glfw.set_window_title(window, f"MOBA | OpenGL {ctx.version_code} | abilities: {labels}")

        while not glfw.window_should_close(window):
            glfw.poll_events()
            if glfw.get_key(window, glfw.KEY_ESCAPE) == glfw.PRESS:
                glfw.set_window_should_close(window, True)
            ctx.clear(0.08, 0.09, 0.12)
            glfw.swap_buffers(window)
    finally:
        glfw.terminate()


if __name__ == "__main__":
    main()
