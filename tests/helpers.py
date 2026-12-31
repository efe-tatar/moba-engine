"""Small helpers for building maps in tests."""

from moba_shared.map_data import MapData, parse_map


def make_map(*rows: str, **layers: str) -> MapData:
    """A map from layout rows; keyword arguments add visual layers (heights=..., decor=...)."""
    text = f'name = "test"\nlayout = """\n{"\n".join(rows)}\n"""\n'
    for key, layer in layers.items():
        if key == "void":
            text += f'void = "{layer}"\n'
            continue
        text += f'{key} = """\n{layer}\n"""\n'
    return parse_map(text)
