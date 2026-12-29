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


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('name = "x"\nlayout = "###\\n##"', "row 1"),
        ('name = "x"\nlayout = "#?#"', "unknown layout character"),
        ('layout = "..."', "'name'"),
        ('name = "x"\nlayout = "#.#"\n[[spawns]]\nx = 0.5\ny = 0.5', "not on open floor"),
        ('name = "x"\nlayout = "..."\nmodes = "arena"', "must be a list"),
        ("name = ", "invalid TOML"),
    ],
)
def test_invalid_maps_are_rejected(text: str, message: str) -> None:
    with pytest.raises(MapError, match=message):
        parse_map(text)
