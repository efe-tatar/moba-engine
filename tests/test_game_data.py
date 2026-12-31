from pathlib import Path

import pytest

from moba_shared.data_reader import DataError
from moba_shared.effects import Damage, DamageOverTime, Projectile, Visual
from moba_shared.game_data import data_hash, load_game_data

DATA = Path(__file__).parent.parent / "data"


def test_real_data_loads() -> None:
    data = load_game_data(DATA)
    yusuf = data.heroes["yusuf"]
    assert yusuf.name == "Yusuf"
    assert [p.resource for p in yusuf.pools] == ["mana"]
    assert yusuf.attack.projectile_speed == 15
    spit = data.abilities["yusuf_fire_spit"]
    assert spit.cost == {"mana": 40}
    (projectile,) = spit.effects
    assert isinstance(projectile, Projectile)
    assert projectile.visual is Visual.FIRE_SPIT
    assert [type(e) for e in projectile.on_hit] == [Damage, DamageOverTime]


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


HERO = """
name = "Test"
abilities = [{abilities}]
[stats]
health = 100
move_speed = 3
[attack]
range = 1
damage = 10
interval = 1
"""
ABILITY = """
name = "Zap"
cooldown = 1
targeting = "self"
{extra}
"""


def test_minimal_hero_loads(tmp_path: Path) -> None:
    data = load_game_data(write(tmp_path, {"heroes/test.toml": HERO.format(abilities="")}))
    assert data.heroes["test"].attack.projectile_speed is None  # melee
    assert data.heroes["test"].pools == ()  # no resource at all is fine


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({"heroes/test.toml": HERO.format(abilities='"nope"')}, "unknown ability 'nope'"),
        ({"abilities/zap.toml": ABILITY.format(extra="cooldwn = 3")}, "unknown key.*cooldwn"),
        ({"abilities/zap.toml": ABILITY.format(extra="cost = { gold = 3 }")}, "unknown resource"),
        (
            {"abilities/zap.toml": ABILITY.format(extra='[[effects]]\ntype = "teleport"')},
            "'type' must be one of",
        ),
        (
            {"abilities/zap.toml": ABILITY.format(extra='[[effects]]\ntype = "damage"')},
            "effects\\[0\\]: missing number 'amount'",
        ),
        ({"heroes/Bad Name.toml": HERO.format(abilities="")}, "file names"),
        ({"resources/mana.toml": 'name = "Mana"\ncolor = "blue"'}, "color"),
    ],
)
def test_bad_data_is_reported_clearly(tmp_path: Path, files: dict[str, str], message: str) -> None:
    with pytest.raises(DataError, match=message):
        load_game_data(write(tmp_path, files))


def test_hash_follows_content_not_line_endings(tmp_path: Path) -> None:
    write(tmp_path, {"heroes/test.toml": HERO.format(abilities="")})
    before = data_hash(tmp_path)
    (tmp_path / "heroes" / "test.toml").write_bytes(
        HERO.format(abilities="").replace("\n", "\r\n").encode()
    )
    assert data_hash(tmp_path) == before
    write(tmp_path, {"heroes/test.toml": HERO.format(abilities="").replace("100", "101")})
    assert data_hash(tmp_path) != before
