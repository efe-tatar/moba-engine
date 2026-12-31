"""Small helpers for tests: building maps, reading amounts from the game data."""

from dataclasses import fields, is_dataclass

from moba_shared.game_data import AbilityDef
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


def first_effect[E](ability: AbilityDef, kind: type[E]) -> E:
    """The first effect of this kind in an ability, looking inside nested effects too: so
    tests can read amounts from the data instead of copying them."""
    todo: list[object] = list(ability.effects)
    while todo:
        effect = todo.pop(0)
        if isinstance(effect, kind):
            return effect
        for f in fields(effect):  # pyright: ignore[reportArgumentType]
            value: object = getattr(effect, f.name)
            if isinstance(value, tuple):
                todo.extend(value)  # pyright: ignore[reportUnknownArgumentType]
            elif is_dataclass(value):  # a status inside an effect, a trigger inside a status
                todo.append(value)
    raise LookupError(f"{ability.id} has no {kind.__name__}")
