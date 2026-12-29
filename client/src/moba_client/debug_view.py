"""2D top-down debug client: `uv run moba-debug-client`.

A throwaway tool to test networking before the 3D client exists.
Right-click to move, S to stop. Uses tkinter (part of Python).
"""

import argparse
import contextlib
import socket
import time
import tkinter as tk
from pathlib import Path

from moba_client.session import ClientSession, SessionState
from moba_shared.constants import DEFAULT_PORT
from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.map_data import MapData, MapError, load_map, map_file
from moba_shared.protocol import MoveOrder, StopOrder

CELL_PX = 32
FRAME_MS = 8
CELL_COLORS = {Cell.FLOOR: "#3a4a35", Cell.WALL: "#7a7570", Cell.VOID: "#101018"}
TEAM_COLORS = ("#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6")


class DebugClient:
    def __init__(self, root: tk.Tk, server: tuple[str, int], name: str, data_dir: Path) -> None:
        self.root = root
        self.data_dir = data_dir
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.connect(server)
        self.sock.setblocking(False)
        self.session = ClientSession(name, time.monotonic())
        self.map: MapData | None = None
        self.click: Vec2 | None = None
        self.error: str | None = None
        self._last_frame = time.monotonic()

        self.canvas = tk.Canvas(root, width=640, height=400, bg="#000", highlightthickness=0)
        self.canvas.pack()
        self.status = tk.Label(root, anchor="w", font=("Consolas", 10))
        self.status.pack(fill="x")
        self.canvas.bind("<Button-3>", self._on_right_click)
        root.bind("<KeyPress-s>", lambda _: self.session.order(StopOrder()))
        root.protocol("WM_DELETE_WINDOW", self._quit)
        root.title(f"MOBA debug client - {name} -> {server[0]}:{server[1]}")

    def frame(self) -> None:
        now = time.monotonic()
        dt, self._last_frame = now - self._last_frame, now
        self._network(now)
        if self.session.accept and self.map is None and self.error is None:
            self._load_map()
        self.session.snapshots.advance(dt)
        self._draw()
        self.root.after(FRAME_MS, self.frame)

    def _network(self, now: float) -> None:
        while True:
            try:
                data = self.sock.recv(2048)
            except BlockingIOError:
                break
            except ConnectionResetError:
                continue  # Windows: server port not open (yet); connect retries cover it
            self.session.receive(data, now)
        for packet in self.session.outgoing(now):
            self._send(packet)

    def _send(self, packet: bytes) -> None:
        # Lost packets are expected with UDP; the session resends what matters.
        with contextlib.suppress(OSError):
            self.sock.send(packet)

    def _load_map(self) -> None:
        assert self.session.accept is not None
        accept = self.session.accept
        try:
            self.map = load_map(map_file(self.data_dir, accept.map_id))
        except (MapError, OSError) as e:
            self.error = f"cannot load map {accept.map_id!r}: {e}"
            return
        if self.map.content_hash != accept.map_hash:
            self.error = f"your copy of map {accept.map_id!r} differs from the server's"
            self.map = None
            return
        grid = self.map.grid
        self.canvas.config(width=grid.width * CELL_PX, height=grid.height * CELL_PX)
        for y in range(grid.height):
            for x in range(grid.width):
                x0, y0 = x * CELL_PX, y * CELL_PX
                self.canvas.create_rectangle(
                    x0, y0, x0 + CELL_PX, y0 + CELL_PX,
                    fill=CELL_COLORS[grid.cell(x, y)], outline="#2a3528",
                )  # fmt: skip

    def _draw(self) -> None:
        self.canvas.delete("dynamic")
        if self.click is not None:
            cx, cy = self.click.x * CELL_PX, self.click.y * CELL_PX
            self.canvas.create_line(cx - 5, cy - 5, cx + 5, cy + 5, fill="#fff", tags="dynamic")
            self.canvas.create_line(cx - 5, cy + 5, cx + 5, cy - 5, fill="#fff", tags="dynamic")

        my_unit = self.session.accept.unit_id if self.session.accept else None
        for u in self.session.snapshots.units():
            x, y, r = u.pos.x * CELL_PX, u.pos.y * CELL_PX, 0.4 * CELL_PX
            color = TEAM_COLORS[u.team % len(TEAM_COLORS)]
            width = 3 if u.id == my_unit else 1
            self.canvas.create_oval(
                x - r, y - r, x + r, y + r, fill=color, outline="#fff", width=width, tags="dynamic"
            )
            tip = u.pos + Vec2.from_angle(u.facing) * 0.6
            self.canvas.create_line(
                x, y, tip.x * CELL_PX, tip.y * CELL_PX, fill="#fff", width=2, tags="dynamic"
            )
        self.status.config(text=self._status_text())

    def _status_text(self) -> str:
        if self.error:
            return f"ERROR: {self.error}"
        match self.session.state:
            case SessionState.CONNECTING:
                return "Connecting..."
            case SessionState.CLOSED:
                return f"Closed: {self.session.close_reason}"
            case SessionState.CONNECTED:
                latest = self.session.snapshots.latest
                tick = latest.tick if latest else "-"
                units = len(latest.units) if latest else 0
                return f"Connected | tick {tick} | {units} units | right-click: move, S: stop"

    def _on_right_click(self, event: "tk.Event[tk.Canvas]") -> None:
        if self.map is None:
            return
        self.click = Vec2(event.x / CELL_PX, event.y / CELL_PX)
        self.session.order(MoveOrder(self.click))

    def _quit(self) -> None:
        for packet in self.session.disconnect():
            self._send(packet)
        self.sock.close()
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA 2D debug client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--name", default="")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    root = tk.Tk()
    client = DebugClient(root, (args.host, args.port), args.name, args.data_dir)
    client.frame()
    root.mainloop()


if __name__ == "__main__":
    main()
