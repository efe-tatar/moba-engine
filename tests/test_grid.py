from helpers import make_map

from moba_shared.geometry import Vec2

GRID = make_map(
    "#####",
    "#...#",
    "#.#.#",
    "#...#",
    "#####",
).grid


def test_outside_the_grid_is_not_walkable() -> None:
    assert not GRID.is_walkable(-1, 2)
    assert not GRID.is_walkable(2, 99)


def test_circle_clear() -> None:
    assert GRID.circle_clear(Vec2(1.5, 1.5), 0.4)
    assert GRID.circle_clear(Vec2(1.5, 1.5), 0.5)  # touching walls is fine
    assert not GRID.circle_clear(Vec2(1.2, 1.5), 0.4)
    assert not GRID.circle_clear(Vec2(2.5, 2.5), 0.1)  # inside the pillar


def test_segment_clear() -> None:
    assert GRID.segment_clear(Vec2(1.5, 1.5), Vec2(3.5, 1.5), 0.4)
    assert not GRID.segment_clear(Vec2(1.5, 1.5), Vec2(3.5, 3.5), 0.4)  # through the pillar


def test_nearest_walkable_cell() -> None:
    assert GRID.nearest_walkable_cell(Vec2(1.5, 1.5)) == (1, 1)
    assert GRID.nearest_walkable_cell(Vec2(0.2, 1.5)) == (1, 1)
    assert GRID.nearest_walkable_cell(Vec2(-10, 1.5)) == (1, 1)
