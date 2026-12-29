"""2D top-down debug client: `uv run moba-debug-client`.

A tool to test the server without the 3D client. Right-click to move, S to stop.
Uses tkinter (part of Python).
"""

import argparse
import time
import tkinter as tk
from pathlib import Path

from moba_client.connection import Connection
from moba_shared.constants import DEFAULT_PORT
from moba_shared.effects import Visual
from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.map_data import MapData
from moba_shared.protocol import AttackOrder, MoveOrder, StopOrder

CELL_PX = 32
FRAME_MS = 8
CELL_COLORS = {Cell.FLOOR: "#3a4a35", Cell.WALL: "#7a7570", Cell.VOID: "#101018"}
TEAM_COLORS = ("#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6")


class DebugClient:
    def __init__(self, root: tk.Tk, conn: Connection) -> None:
        self.root = root
        self.conn = conn
        self.drawn_map: MapData | None = None
        self.click: Vec2 | None = None
        self._last_frame = time.monotonic()

        self.canvas = tk.Canvas(root, width=640, height=400, bg="#000", highlightthickness=0)
        self.canvas.pack()
        self.status = tk.Label(root, anchor="w", font=("Consolas", 10))
        self.status.pack(fill="x")
        self.canvas.bind("<Button-3>", self._on_right_click)
        root.bind("<KeyPress-s>", lambda _: conn.order(StopOrder()))
        root.protocol("WM_DELETE_WINDOW", self._quit)
        host, port = conn.server
        root.title(f"MOBA debug client - {conn.session.name} -> {host}:{port}")

    def frame(self) -> None:
        now = time.monotonic()
        dt, self._last_frame = now - self._last_frame, now
        self.conn.update(now)
        if self.conn.map is not None and self.drawn_map is None:
            self._draw_map(self.conn.map)
        self.conn.session.snapshots.advance(dt)
        self._draw()
        self.root.after(FRAME_MS, self.frame)

    def _draw_map(self, map_data: MapData) -> None:
        self.drawn_map = map_data
        grid = map_data.grid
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

        for u in self.conn.session.snapshots.units():
            if u.dead:
                continue
            x, y, r = u.pos.x * CELL_PX, u.pos.y * CELL_PX, 0.4 * CELL_PX
            color = TEAM_COLORS[u.team % len(TEAM_COLORS)]
            width = 3 if u.id == self.conn.my_unit_id else 1
            self.canvas.create_oval(
                x - r, y - r, x + r, y + r, fill=color, outline="#fff", width=width, tags="dynamic"
            )
            tip = u.pos + Vec2.from_angle(u.facing) * 0.6
            self.canvas.create_line(
                x, y, tip.x * CELL_PX, tip.y * CELL_PX, fill="#fff", width=2, tags="dynamic"
            )
            bar = u.health / max(1, u.max_health)
            top = y - r - 7
            self.canvas.create_rectangle(x - r, top, x + r, top + 4, fill="#300", tags="dynamic")
            self.canvas.create_rectangle(
                x - r, top, x - r + 2 * r * bar, top + 4, fill="#4c4", width=0, tags="dynamic"
            )
        for p in self.conn.session.snapshots.projectiles():
            px, py = p.pos.x * CELL_PX, p.pos.y * CELL_PX
            owner = next((u for u in self.conn.session.snapshots.units() if u.id == p.owner), None)
            if p.visual == Visual.HOOK and owner is not None:
                ox, oy = owner.pos.x * CELL_PX, owner.pos.y * CELL_PX
                self.canvas.create_line(ox, oy, px, py, fill="#999", dash=(3, 2), tags="dynamic")
            self.canvas.create_oval(px - 4, py - 4, px + 4, py + 4, fill="#fa3", tags="dynamic")
        hint = " | right-click: move/attack, S: stop" if self.conn.map else ""
        self.status.config(text=self.conn.status_text() + hint)

    def _on_right_click(self, event: "tk.Event[tk.Canvas]") -> None:
        if self.drawn_map is None:
            return
        point = Vec2(event.x / CELL_PX, event.y / CELL_PX)
        for u in self.conn.session.snapshots.units():
            if not u.dead and u.id != self.conn.my_unit_id and u.pos.distance_to(point) < 0.5:
                self.conn.order(AttackOrder(u.id))
                return
        self.click = point
        self.conn.order(MoveOrder(point))

    def _quit(self) -> None:
        self.conn.close()
        self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(description="MOBA 2D debug client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--name", default="")
    parser.add_argument("--hero", default="yusuf")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    root = tk.Tk()
    conn = Connection(args.host, args.port, args.name, args.data_dir, args.hero)
    client = DebugClient(root, conn)
    client.frame()
    root.mainloop()


if __name__ == "__main__":
    main()
