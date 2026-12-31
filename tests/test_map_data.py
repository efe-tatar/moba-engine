from pathlib import Path

import pytest

from moba_shared.geometry import Vec2
from moba_shared.grid import Cell
from moba_shared.map_data import MapError, load_map, parse_map

DATA = Path(__file__).parent.parent / "data"


def test_test_arena_loads() -> None:
    m = load_map(DATA / "maps" / "test_arena.toml")
    assert m.name == "Test Arena"
    assert (m.grid.width, m.grid.height) == (24, 16)
    assert m.grid.cell(0, 0) is Cell.WALL
    assert m.grid.cell(1, 1) is Cell.FLOOR
    assert m.grid.cell(9, 5) is Cell.VOID
    assert {s.team for s in m.spawns} == {0, 1, None}
    assert m.spawns[0].pos == Vec2(2.5, 2.5)


def test_every_map_file_loads() -> None:
    files = list((DATA / "maps").glob("*.toml"))
    assert files
    for f in files:
        load_map(f)


def test_shipyard_is_four_ships_on_the_water() -> None:
    m = load_map(DATA / "maps" / "shipyard.toml")
    assert m.look.void == "water"
    assert m.teams == 2
    assert sorted(s.team or 0 for s in m.spawns) == [0] * 5 + [1] * 5
    # Turned a quarter turn about the middle, the layout is the same: fair for every ship.
    n = m.grid.width
    assert m.grid.height == n
    for y in range(n):
        for x in range(n):
            assert m.grid.cell(x, y) is m.grid.cell(n - 1 - y, x)


def test_the_void_looks_like_sky_unless_the_map_says_water() -> None:
    assert parse_map('name = "x"\nlayout = "..."').look.void == "sky"
    assert parse_map('name = "x"\nlayout = "..."\nvoid = "water"').look.void == "water"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('name = "x"\nlayout = "###\\n##"', "row 1"),
        ('name = "x"\nlayout = "#?#"', "unknown layout character"),
        ('layout = "..."', "'name'"),
        ('name = "x"\nlayout = "#.#"\n[[spawns]]\nx = 0.5\ny = 0.5', "not on open floor"),
        ('name = "x"\nlayout = "..."\nmodes = "arena"', "must be a list"),
        ("name = ", "invalid TOML"),
        ('name = "x"\nlayout = "..."\nvoid = "lava"', "'void'"),
    ],
)
def test_invalid_maps_are_rejected(text: str, message: str) -> None:
    with pytest.raises(MapError, match=message):
        parse_map(text)
