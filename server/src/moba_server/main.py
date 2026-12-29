"""Server entry point: `uv run moba-server`."""

import argparse
import time

from moba_server.tick_clock import TickClock
from moba_shared.constants import DEFAULT_PORT, PROTOCOL_VERSION, TICK_DT, TICK_RATE


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA dedicated server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()

    print(
        f"Server on {args.host}:{args.port} | protocol v{PROTOCOL_VERSION} | {TICK_RATE} Hz"
        " | Ctrl+C to stop"
    )
    clock = TickClock(TICK_DT)
    tick = 0
    try:
        while True:
            for _ in range(clock.due_ticks()):
                tick += 1  # the simulation step will go here
                if tick % (TICK_RATE * 10) == 0:
                    print(f"tick {tick}")
            time.sleep(clock.time_until_next())
    except KeyboardInterrupt:
        print("Server stopped.")


if __name__ == "__main__":
    main()
