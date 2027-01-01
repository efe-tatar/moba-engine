"""Key bindings by physical key position.

GLFW key codes name the key at that position on a US keyboard, whatever the layout:
KEY_Q is "A" on AZERTY. So bindings follow positions, and the labels shown to the
player come from their layout (`key_label`).
"""

from enum import Enum, auto

import glfw


class Action(Enum):
    ABILITY_1 = auto()
    ABILITY_2 = auto()
    ABILITY_3 = auto()
    ABILITY_4 = auto()
    STOP = auto()
    ATTACK_MOVE = auto()
    """Then left-click: walk there, fighting the enemies met on the way."""
    CAMERA_LOCK = auto()
    CAMERA_CENTER = auto()
    """Hold to keep the camera on your hero."""
    SCOREBOARD = auto()
    """Hold to show the scoreboard."""
    FULLSCREEN = auto()
    QUIT = auto()


ABILITY_ACTIONS = (Action.ABILITY_1, Action.ABILITY_2, Action.ABILITY_3, Action.ABILITY_4)
"""In slot order."""

DEFAULT_BINDINGS: dict[Action, int] = {
    Action.ABILITY_1: glfw.KEY_Q,
    Action.ABILITY_2: glfw.KEY_W,
    Action.ABILITY_3: glfw.KEY_E,
    Action.ABILITY_4: glfw.KEY_R,
    Action.STOP: glfw.KEY_S,
    Action.ATTACK_MOVE: glfw.KEY_A,
    Action.CAMERA_LOCK: glfw.KEY_Y,
    Action.CAMERA_CENTER: glfw.KEY_SPACE,
    Action.SCOREBOARD: glfw.KEY_TAB,
    Action.FULLSCREEN: glfw.KEY_F11,
    Action.QUIT: glfw.KEY_ESCAPE,
}

_SPECIAL_NAMES = {
    glfw.KEY_SPACE: "Space",
    glfw.KEY_ESCAPE: "Esc",
    glfw.KEY_TAB: "Tab",
    glfw.KEY_F11: "F11",
}


def key_label(key: int) -> str:
    """What this physical key is labelled on the user's keyboard layout."""
    if key in _SPECIAL_NAMES:
        return _SPECIAL_NAMES[key]
    name = glfw.get_key_name(key, 0)
    return name.upper() if name else "?"
