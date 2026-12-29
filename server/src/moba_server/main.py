"""Server entry point: `uv run moba-server`."""

import argparse
import time
from pathlib import Path

from moba_server.tick_clock import TickClock
from moba_shared.constants import DEFAULT_PORT, PROTOCOL_VERSION, TICK_DT, TICK_RATE
from moba_shared.map_data import load_map
from moba_shared.simulation import Simulation


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA dedicated server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--map", type=Path, default=Path("data/maps/test_arena.toml"))
    args = parser.parse_args()
    sim = Simulation(load_map(args.map))

    print(
        f"Server on {args.host}:{args.port} | map {sim.map.name!r} | protocol v{PROTOCOL_VERSION}"
        f" | {TICK_RATE} Hz"
        " | Ctrl+C to stop"
    )
    clock = TickClock(TICK_DT)
    try:
        while True:
            for _ in range(clock.due_ticks()):
                sim.step()
                if sim.tick % (TICK_RATE * 10) == 0:
                    print(f"tick {sim.tick}")
            time.sleep(clock.time_until_next())
    except KeyboardInterrupt:
        print("Server stopped.")


if __name__ == "__main__":
    main()
