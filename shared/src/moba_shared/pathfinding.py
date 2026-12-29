"""A* on the grid, then path smoothing so units walk in straight lines."""

import heapq
import math

from moba_shared.geometry import Vec2
from moba_shared.grid import CellCoord, Grid

_SQRT2 = math.sqrt(2)
_NEIGHBORS = (
    (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
    (1, 1, _SQRT2), (1, -1, _SQRT2), (-1, 1, _SQRT2), (-1, -1, _SQRT2),
)  # fmt: skip


def find_path(grid: Grid, start: Vec2, goal: Vec2, radius: float) -> list[Vec2]:
    """Waypoints a unit of `radius` at `start` should walk through to get to `goal`.

    The start itself is not included. A goal inside a wall is moved to the nearest walkable
    cell; an unreachable goal is replaced by the closest point the unit can reach.
    Returns [] if the unit cannot or need not move.
    """
    goal_cell = grid.nearest_walkable_cell(goal)
    if goal_cell is None:
        return []
    goal_point = goal if _usable_exact_goal(grid, goal, radius) else grid.cell_center(goal_cell)

    if grid.segment_clear(start, goal_point, radius):
        return [] if goal_point == start else [goal_point]

    start_cell = grid.cell_of(start)
    if not grid.is_walkable(*start_cell):
        return []
    cells, reached = _astar(grid, start_cell, goal_cell)
    points = [grid.cell_center(c) for c in cells[1:]]
    if not grid.segment_clear(start, points[0] if points else goal_point, radius):
        points.insert(0, grid.cell_center(start_cell))
    if reached:
        last = points[-1] if points else start
        points.append(goal_point if grid.segment_clear(last, goal_point, radius) else last)
    return _smooth(grid, start, points, radius)


def _usable_exact_goal(grid: Grid, goal: Vec2, radius: float) -> bool:
    return grid.is_walkable(*grid.cell_of(goal)) and grid.circle_clear(goal, radius)


def _astar(grid: Grid, start: CellCoord, goal: CellCoord) -> tuple[list[CellCoord], bool]:
    """Cells from start to goal (both included), and whether the goal was reached.

    If it is unreachable, the path leads to the explored cell closest to the goal instead.
    """
    gx, gy = goal

    def heuristic(c: CellCoord) -> float:  # octile distance
        dx, dy = abs(c[0] - gx), abs(c[1] - gy)
        return dx + dy + (_SQRT2 - 2) * min(dx, dy)

    g_cost = {start: 0.0}
    came_from: dict[CellCoord, CellCoord] = {}
    closed: set[CellCoord] = set()
    open_heap = [(heuristic(start), 0, start)]
    counter = 0
    best, best_h = start, heuristic(start)

    while open_heap:
        _, _, current = heapq.heappop(open_heap)
        if current in closed:
            continue
        if current == goal:
            return _reconstruct(came_from, current), True
        closed.add(current)
        h = heuristic(current)
        if h < best_h:
            best, best_h = current, h

        cx, cy = current
        for dx, dy, cost in _NEIGHBORS:
            nx, ny = cx + dx, cy + dy
            if not grid.is_walkable(nx, ny):
                continue
            # No cutting corners: a diagonal step needs both side cells free.
            if dx and dy and not (grid.is_walkable(cx + dx, cy) and grid.is_walkable(cx, cy + dy)):
                continue
            ng = g_cost[current] + cost
            if ng < g_cost.get((nx, ny), math.inf):
                g_cost[(nx, ny)] = ng
                came_from[(nx, ny)] = current
                counter += 1
                heapq.heappush(open_heap, (ng + heuristic((nx, ny)), counter, (nx, ny)))

    return _reconstruct(came_from, best), False


def _reconstruct(came_from: dict[CellCoord, CellCoord], end: CellCoord) -> list[CellCoord]:
    path = [end]
    while path[-1] in came_from:
        path.append(came_from[path[-1]])
    path.reverse()
    return path


def _smooth(grid: Grid, start: Vec2, points: list[Vec2], radius: float) -> list[Vec2]:
    """Skip waypoints that can be reached directly from an earlier one."""
    result: list[Vec2] = []
    anchor = start
    i = 0
    while i < len(points):
        j = i
        while j + 1 < len(points) and grid.segment_clear(anchor, points[j + 1], radius):
            j += 1
        if points[j] != anchor:
            result.append(points[j])
        anchor = points[j]
        i = j + 1
    return result
