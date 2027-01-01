"""Values both programs must agree on."""

from typing import Final

PROTOCOL_VERSION: Final = 10
"""Bumped on any incompatible network change; checked during the handshake."""

TICK_RATE: Final = 30
"""Server simulation ticks per second."""

TICK_DT: Final = 1.0 / TICK_RATE
"""Simulation time step, in seconds."""

DEFAULT_PORT: Final = 27015
