"""Small helpers for building maps in tests."""

from moba_shared.map_data import MapData, parse_map


def make_map(*rows: str) -> MapData:
    layout = "\n".join(rows)
    return parse_map(f'name = "test"\nlayout = """\n{layout}\n"""\n')
