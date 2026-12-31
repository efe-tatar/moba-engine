"""Statuses: stat modifiers, refreshing and stacking, shields, triggers, and power-ups."""

import dataclasses
import math
import tomllib
from pathlib import Path

import pytest
from helpers import make_map

from moba_server.game_server import GameServer
from moba_shared.combat import CastContext, add_status, damage, run_effects
from moba_shared.commands import AttackCommand, CastCommand, MoveCommand
from moba_shared.constants import PROTOCOL_VERSION
from moba_shared.data_reader import DataError, Table
from moba_shared.effects import ApplyStatus, Effect, StatusDef, parse_effect
from moba_shared.game_data import load_game_data
from moba_shared.geometry import Vec2
from moba_shared.map_data import MapError, load_map, map_file, parse_map
from moba_shared.protocol import (
    ConnectRequest,
    PowerupState,
    SelfState,
    Snapshot,
    StatusState,
    decode,
    encode,
)
from moba_shared.simulation import Simulation
from moba_shared.units import Unit

DATA_DIR = Path(__file__).parent.parent / "data"
DATA = load_game_data(DATA_DIR)
HOOKER = dataclasses.replace(DATA.heroes["hooker"], health_regen=0.0)
YUSUF = dataclasses.replace(DATA.heroes["yusuf"], health_regen=0.0)
OPEN = make_map(*["." * 30] * 12)


def effect(text: str) -> Effect:
    return parse_effect(Table(tomllib.loads(text), "test"))


def status(text: str) -> StatusDef:
    made = effect('type = "status"\n' + text)
    assert isinstance(made, ApplyStatus)
    return made.status


def setup() -> tuple[Simulation, Unit, Unit]:
    sim = Simulation(OPEN, DATA)
    me = sim.spawn_hero(HOOKER, team=0, pos=Vec2(5.5, 5.5))
    foe = sim.spawn_hero(YUSUF, team=1, pos=Vec2(6.5, 5.5))
    return sim, me, foe


def run_for(sim: Simulation, seconds: float) -> None:
    for _ in range(round(seconds / sim.dt)):
        sim.step()


def cast_on(sim: Simulation, caster: Unit, target: Unit, effects: tuple[Effect, ...]) -> None:
    ctx = CastContext(caster.id, caster.team, caster.pos, target.pos, Vec2(1, 0), target.id)
    run_effects(sim, effects, ctx)


# --- reading statuses -----------------------------------------------------------------------


def test_modifiers_are_flat_percent_or_multiplier() -> None:
    s = status('duration = 3\nmodifiers = { move_speed = "+40%", max_health = "+100", '
               'damage_taken = "x0.5", attack_damage = -5 }')  # fmt: skip
    by_stat = {m.stat: m for m in s.modifiers}
    assert by_stat["move_speed"].percent == 40
    assert by_stat["max_health"].flat == 100
    assert by_stat["damage_taken"].multiplier == 0.5
    assert by_stat["attack_damage"].flat == -5
    assert (s.duration, s.stacking, s.trigger) == (3, "refresh", None)
    assert status("").duration == math.inf  # no duration: until removed


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('modifiers = { luck = "+1" }', "unknown stat"),
        ('modifiers = { move_speed = "fast" }', "must be like"),
        ('stacking = "forever"', "stacking"),
        ('[trigger]\nwhen = "sneeze"', "when"),
        ('[trigger]\nwhen = "kill"\non = "everyone"', "on"),
        ("colour = 1", "unknown key"),
    ],
)
def test_bad_statuses_are_rejected(text: str, message: str) -> None:
    with pytest.raises(DataError, match=message):
        status(text)


def test_named_statuses_are_listed_for_the_hud() -> None:
    assert {"Haste", "Fury", "Leech", "Mending", "Power Punch", "Overdrive"} <= set(
        DATA.status_names
    )
    assert DATA.powerup_ids == ("fury", "haste", "health_pack", "leech")


# --- stats ----------------------------------------------------------------------------------


def test_stats_add_flats_then_percents_then_multiply() -> None:
    sim, me, _ = setup()
    add_status(sim, me, status('modifiers = { move_speed = "+1" }'), me.id)
    add_status(sim, me, status('modifiers = { move_speed = "+50%" }'), me.id)
    add_status(sim, me, status('modifiers = { move_speed = "x0.5" }'), me.id)
    assert me.current_speed() == pytest.approx((HOOKER.move_speed + 1) * 1.5 * 0.5)


def test_the_same_status_restarts_and_a_stacking_one_adds_up() -> None:
    sim, me, _ = setup()
    haste = status('id = "haste"\nduration = 4\nmodifiers = { move_speed = "x1.5" }')
    add_status(sim, me, haste, me.id)
    run_for(sim, 2.0)
    add_status(sim, me, haste, me.id)
    assert len(me.statuses) == 1
    assert me.statuses[0].until == pytest.approx(sim.time + 4)
    assert me.current_speed() == pytest.approx(HOOKER.move_speed * 1.5)
    stacking = status('duration = 4\nstacking = "stack"\nmodifiers = { move_speed = "x1.5" }')
    add_status(sim, me, stacking, me.id)
    add_status(sim, me, stacking, me.id)
    assert me.current_speed() == pytest.approx(HOOKER.move_speed * 1.5**3)
    run_for(sim, 4.1)
    assert not me.statuses and me.current_speed() == HOOKER.move_speed


def test_a_zone_ticking_a_slow_does_not_stack_it() -> None:
    sim, me, foe = setup()
    slow = effect('type = "speed"\nmultiplier = 0.7\nduration = 0.3')
    for _ in range(3):
        cast_on(sim, me, foe, (slow,))
    assert foe.current_speed() == pytest.approx(YUSUF.move_speed * 0.7)


def test_max_health_raises_health_with_it_and_only_caps_it_on_the_way_down() -> None:
    sim, me, _ = setup()
    damage(sim, me, 100, source=0)
    add_status(sim, me, status('duration = 2\nmodifiers = { max_health = "+200" }'), me.id)
    assert (me.max_health, me.health) == (HOOKER.health + 200, HOOKER.health + 100)
    run_for(sim, 2.1)
    assert (me.max_health, me.health) == (HOOKER.health, HOOKER.health)


def test_damage_dealt_and_taken_scale_hits_before_shields() -> None:
    sim, me, foe = setup()
    add_status(sim, me, status('modifiers = { damage_dealt = "+50%" }'), me.id)
    add_status(sim, foe, status('modifiers = { damage_taken = "x0.5" }\nshield = 30'), foe.id)
    damage(sim, foe, 100, me.id)  # 100 * 1.5 * 0.5 = 75, of which the shield takes 30
    assert foe.health == YUSUF.health - 45
    assert foe.shield() == 0
    assert foe.statuses  # it also changes damage taken, so it stays without its shield


def test_attack_speed_and_attack_damage_change_basic_attacks() -> None:
    sim, me, foe = setup()
    add_status(sim, me, status('modifiers = { attack_speed = "+100%", attack_damage = "+36" }'), 0)
    sim.submit(AttackCommand(me.id, foe.id))
    run_for(sim, 2.0)
    assert HOOKER.attack is not None
    hits = round((YUSUF.health - foe.health) / (HOOKER.attack.damage + 36))
    assert hits == math.ceil(2.0 / (HOOKER.attack.interval / 2))


def test_structures_shrug_off_enemy_statuses_but_take_allied_ones() -> None:
    sim = Simulation(OPEN, DATA)
    turret = sim.spawn_structure(DATA.structures["turret"], team=0, pos=Vec2(10, 6))
    foe = sim.spawn_hero(YUSUF, team=1, pos=Vec2(14, 6))
    friend = sim.spawn_hero(YUSUF, team=0, pos=Vec2(8, 6))
    armour = (effect('type = "status"\nmodifiers = { damage_taken = "x0.5" }'),)
    cast_on(sim, foe, turret, armour)
    assert not turret.statuses
    cast_on(sim, friend, turret, armour)
    assert turret.statuses


def test_heal_and_restore_stop_at_the_maximum() -> None:
    sim, me, _ = setup()
    damage(sim, me, 50, source=0)
    mana = me.pools[0]
    mana.value = mana.max - 10
    cast_on(sim, me, me, (effect('type = "heal"\namount = 80'),))
    cast_on(sim, me, me, (effect(f'type = "restore"\nresource = "{mana.resource}"\namount = 80'),))
    assert (me.health, mana.value) == (me.max_health, mana.max)


def test_restoring_an_unknown_resource_is_a_data_error(tmp_path: Path) -> None:
    for folder in ("heroes", "abilities", "resources"):
        (tmp_path / folder).mkdir()
    (tmp_path / "powerups").mkdir()
    (tmp_path / "powerups" / "odd.toml").write_text(
        'name = "Odd"\ncolor = "#ffffff"\nrespawn = 5\n'
        '[[effects]]\ntype = "restore"\nresource = "gold"\namount = 1\n'
    )
    with pytest.raises(DataError, match="unknown resource 'gold'"):
        load_game_data(tmp_path)


# --- triggers -------------------------------------------------------------------------------


def thorns(amount: float) -> StatusDef:
    return status(
        f'[trigger]\nwhen = "damaged"\n[[trigger.effects]]\ntype = "damage"\namount = {amount}'
    )


def test_a_damaged_trigger_hits_back_the_attacker() -> None:
    sim, me, foe = setup()
    add_status(sim, me, thorns(15), me.id)
    damage(sim, me, 40, foe.id)
    assert foe.health == YUSUF.health - 15


def test_triggers_do_not_set_off_triggers() -> None:
    sim, me, foe = setup()
    add_status(sim, me, thorns(15), me.id)
    add_status(sim, foe, thorns(15), foe.id)
    damage(sim, me, 40, foe.id)  # my thorns hit back; theirs must not answer
    assert (me.health, foe.health) == (HOOKER.health - 40, YUSUF.health - 15)


def test_charges_run_out_and_end_the_status() -> None:
    sim, me, foe = setup()
    twice = status(
        '[trigger]\nwhen = "ability_hit"\ncharges = 2\n'
        '[[trigger.effects]]\ntype = "damage"\namount = 10'
    )
    add_status(sim, me, twice, me.id)
    for _ in range(3):
        damage(sim, foe, 1, me.id)
    assert foe.health == YUSUF.health - 3 - 20
    assert not me.statuses


def test_a_kill_trigger_fires_for_the_killer() -> None:
    sim, me, foe = setup()
    bloodlust = status(
        '[trigger]\nwhen = "kill"\non = "self"\n[[trigger.effects]]\ntype = "heal"\namount = 99'
    )
    add_status(sim, me, bloodlust, me.id)
    damage(sim, me, 100, source=0)
    damage(sim, foe, 10_000, me.id)
    assert foe.dead
    assert me.health == HOOKER.health - 1


def test_a_cast_trigger_fires_after_the_ability() -> None:
    sim, me, _ = setup()
    me.pools[0].value = me.pools[0].max
    focus = status(
        '[trigger]\nwhen = "cast"\n[[trigger.effects]]\ntype = "status"\nname = "Focus"\n'
        'duration = 2\nmodifiers = { move_speed = "x1.2" }'
    )
    add_status(sim, me, focus, me.id)
    sim.submit(CastCommand(me.id, 1, me.pos))  # Overdrive: x1.6 for 4 s
    sim.step()
    assert me.current_speed() == pytest.approx(HOOKER.move_speed * 1.6 * 1.2)


def test_leech_heals_its_holder_on_every_hit() -> None:
    sim, me, foe = setup()
    damage(sim, me, 200, source=0)
    cast_on(sim, me, me, DATA.powerups["leech"].effects)
    sim.submit(AttackCommand(me.id, foe.id))
    run_for(sim, 2.5)
    assert HOOKER.attack is not None
    hits = round((YUSUF.health - foe.health) / HOOKER.attack.damage)
    assert hits >= 2
    assert me.health == HOOKER.health - 200 + 25 * hits


# --- power-ups ------------------------------------------------------------------------------


def powerup_map(kind: str = "haste") -> str:
    rows = "\n".join(["." * 20] * 6)
    return f'name = "p"\nlayout = """\n{rows}\n"""\n[[powerups]]\nkind = "{kind}"\nx = 10\ny = 3\n'


def test_maps_place_power_ups_on_open_floor() -> None:
    (spot,) = parse_map(powerup_map()).powerups
    assert (spot.kind, spot.pos) == ("haste", Vec2(10, 3))
    with pytest.raises(MapError, match="open floor"):
        parse_map(powerup_map().replace("x = 10", "x = 99"))
    with pytest.raises(ValueError, match="unknown power-up"):
        Simulation(parse_map(powerup_map("nothing")), DATA)
    bridge = load_map(map_file(DATA_DIR, "sky_bridge"))
    assert {s.kind for s in bridge.powerups} == {"health_pack", "haste", "fury"}


def test_a_hero_walking_over_a_power_up_takes_it_and_it_comes_back() -> None:
    sim = Simulation(parse_map(powerup_map()), DATA)
    me = sim.spawn_hero(YUSUF, team=0, pos=Vec2(4, 3))
    (spot,) = sim.powerups
    sim.submit(MoveCommand(me.id, Vec2(16, 3)))
    run_for(sim, 2.0)
    assert [s.definition.name for s in me.statuses] == ["Haste"]
    assert spot.ready_at == pytest.approx(DATA.powerups["haste"].respawn, abs=2.0)
    taken_at = spot.ready_at
    sim.submit(MoveCommand(me.id, Vec2(4, 3)))  # back over the spot: nothing to take now
    run_for(sim, 2.0)
    assert spot.ready_at == taken_at


def test_minions_and_dead_heroes_do_not_take_power_ups() -> None:
    sim = Simulation(parse_map(powerup_map()), DATA)
    knight = DATA.minions["knight"]
    sim.spawn_minion(knight, 0, Vec2(10, 3), (Vec2(10, 3), Vec2(10, 3)))
    ghost = sim.spawn_hero(YUSUF, team=0, pos=Vec2(10, 3))
    damage(sim, ghost, 10_000, source=0)
    sim.step()
    assert sim.time >= sim.powerups[0].ready_at  # still up


def test_power_ups_appear_at_their_first_spawn_time() -> None:
    sim = Simulation(parse_map(powerup_map("fury")), DATA)
    sim.spawn_hero(YUSUF, team=0, pos=Vec2(10, 3))
    run_for(sim, 1.0)
    assert sim.powerups[0].ready_at == DATA.powerups["fury"].first_spawn  # not yet taken


def test_snapshots_send_power_ups_that_are_up_and_named_statuses() -> None:
    server = GameServer("training", load_map(map_file(DATA_DIR, "training")), DATA)
    addr = ("127.0.0.1", 5000)
    server.receive(encode(ConnectRequest(PROTOCOL_VERSION, "A", "hooker")), addr, 0.0)
    (unit,) = [u for u in server.sim.units.values() if u.hero is not None]
    cast_on(server.sim, unit, unit, DATA.powerups["haste"].effects)
    snaps = [m for m in (decode(data) for data, _ in server.step(0.0)) if isinstance(m, Snapshot)]
    (snap,) = snaps
    up = {DATA.powerup_ids[p.kind] for p in snap.powerups}
    assert up == {"health_pack", "haste"}  # Fury and Leech come later
    (shown,) = snap.me.statuses
    assert DATA.status_names[shown.name] == "Haste"
    assert shown.total == 10 and shown.left == pytest.approx(10, abs=0.1)


def test_power_ups_and_statuses_survive_the_network() -> None:
    snapshot = Snapshot(
        1, 0, (), me=SelfState((), 0.0, (StatusState(2, 3.5, 10.0),)),
        powerups=(PowerupState(77, 1, Vec2(8.0, 14.0)),),
    )  # fmt: skip
    assert decode(encode(snapshot)) == snapshot
