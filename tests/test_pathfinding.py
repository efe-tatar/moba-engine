from pathlib import Path

from helpers import make_map

from moba_shared.geometry import Vec2
from moba_shared.grid import Grid
from moba_shared.map_data import load_map
from moba_shared.pathfinding import find_path

R = 0.4


def assert_walkable_path(grid: Grid, start: Vec2, path: list[Vec2]) -> None:
    previous = start
    for point in path:
        assert grid.segment_clear(previous, point, R), f"{previous} -> {point} hits terrain"
        previous = point


def test_open_ground_is_a_straight_line() -> None:
    grid = make_map("......", "......", "......").grid
    assert find_path(grid, Vec2(0.5, 0.5), Vec2(5.2, 2.3), R) == [Vec2(5.2, 2.3)]


def test_no_path_needed_when_already_there() -> None:
    grid = make_map("...").grid
    assert find_path(grid, Vec2(1.5, 0.5), Vec2(1.5, 0.5), R) == []


def test_goes_around_a_wall() -> None:
    grid = make_map(
        ".......",
        "...#...",
        "...#...",
        "...#...",
        ".......",
    ).grid
    start, goal = Vec2(1.5, 2.5), Vec2(5.5, 2.5)
    path = find_path(grid, start, goal, R)
    assert path[-1] == goal
    assert len(path) <= 3  # smoothed, not one waypoint per cell
    assert_walkable_path(grid, start, path)


def test_does_not_cut_corners_between_diagonal_walls() -> None:
    grid = make_map(
        "....",
        ".#..",
        "..#.",
        "....",
    ).grid
    start, goal = Vec2(2.5, 1.5), Vec2(1.5, 2.5)
    path = find_path(grid, start, goal, R)
    assert path[-1] == goal
    assert len(path) > 1  # must walk around, not squeeze through the corner
    assert_walkable_path(grid, start, path)


def test_goal_inside_a_wall_goes_to_nearest_floor() -> None:
    grid = make_map(
        "#####",
        "#...#",
        "#####",
    ).grid
    path = find_path(grid, Vec2(1.5, 1.5), Vec2(4.5, 1.5), R)
    assert path == [Vec2(3.5, 1.5)]


def test_unreachable_goal_gets_as_close_as_possible() -> None:
    grid = make_map(
        "........",
        "....#...",
        "....#.~~",
        "....#.~.",
    ).grid
    start = Vec2(0.5, 3.5)
    path = find_path(grid, start, Vec2(7.5, 3.5), R)  # (7, 3) is enclosed by void and wall
    assert path
    assert path[-1].distance_to(Vec2(7.5, 3.5)) < 2.5
    assert_walkable_path(grid, start, path)


def test_every_path_in_the_test_arena_is_walkable() -> None:
    grid = load_map(Path(__file__).parent.parent / "data" / "maps" / "test_arena.toml").grid
    floor = [
        Vec2(x + 0.5, y + 0.5)
        for y in range(grid.height)
        for x in range(grid.width)
        if grid.is_walkable(x, y)
    ]
    start = Vec2(2.5, 2.5)
    for goal in floor[::7]:
        assert_walkable_path(grid, start, find_path(grid, start, goal, R))
