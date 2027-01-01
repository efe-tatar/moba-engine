# Statuses, triggers and power-ups

How buffs, debuffs, shields, on-hit effects and power-ups work in the simulation, and
where each one sits in a server tick. Every rule here is in `moba_shared`. The client only
draws what the snapshots say.

## Summary

Everything that lasts on a unit is a **status**: a slow, a buff, a shield, a "next attack
stuns" punch. A status can hold stat modifiers, a shield and a trigger. **Stats** are worked
out from the base value and the statuses each time they are read, so ending a status never
needs an undo. **Triggers** are how on-hit effects, procs and passives all work. **Damage**
always goes through one function, and triggers fire at its end. **Power-ups** are map
objects that run an effect list on the hero who takes them.

| Rule | Decision |
|---|---|
| Same status again | Refreshes its time, shield and charges. `stacking = "stack"` adds a copy instead. |
| What counts as "the same" | The same `id`, from any source. Without an id, the same piece of data. |
| Trigger depth | 1: a hit made by a trigger fires no triggers. |
| Credit | Whoever holds the status, or cast the ability, gets the kill and the assist. |
| Order | Triggers fire at once, inside the stage where the hit happened, depth first. |
| Structures | Ignore enemies' stuns and statuses, and can't be pulled. |

The main types:

| Python | File | What it is |
|---|---|---|
| `StatusDef` | `effects.py` | The data: duration, `id`, `name`, `stacking`, `modifiers`, `shield`, `trigger` |
| `Modifier` | `effects.py` | One change to one stat: `flat`, `percent`, `multiplier` |
| `Trigger` | `effects.py` | `when`, `charges`, `effects`, `on_self` |
| `ApplyStatus` | `effects.py` | The effect that puts a `StatusDef` on a unit |
| `Heal`, `Restore`, `ResetAttack` | `effects.py` | Effects on one unit, with no duration |
| `Status` | `units.py` | A status a unit has right now: its `definition`, `key`, `source`, `until`, `shield` and `charges` left |
| `Unit.statuses` | `units.py` | The list of `Status`; `Unit.stat()` reads it |
| `CastContext` | `combat.py` | Who an effect runs as and aims at; `triggered=True` inside triggers |
| `Via` | `combat.py` | What a hit came from: `"ability"`, `"attack"`, `"dot"`, `"trigger"` |
| `PowerupDef` | `game_data.py` | A power-up kind from `data/powerups/*.toml` |
| `PowerupSpot` | `map_data.py` | A `[[powerups]]` entry of a map: kind and position |
| `LivePowerup` | `units.py` | A spot in a running game, with `ready_at` |
| `StatusState`, `PowerupState` | `protocol.py` | What snapshots send about them |

## 1. The layers

A player's order and a minion's decision are the same thing to the simulation: both only
set intents on a `Unit`. Everything that then changes the world is an `Effect`, whatever
it comes from.

```mermaid
flowchart TB
    O["Player orders<br/>MoveOrder, AttackOrder, CastOrder, AttackMoveOrder<br/>GameServer._apply_input"] --> C
    AI["Minion and turret AI, attack-move<br/>minions.think, Simulation._pick_structure_target,<br/>Simulation._attack_move"] --> I
    C["Commands<br/>MoveCommand, AttackCommand, CastCommand, AttackMoveCommand<br/>Simulation.submit"] --> I
    I["Intents on Unit<br/>move_goal, path, attack_target"] -->|unless dead, stunned or dashing| A
    A["Actions<br/>Simulation._act: update_dash, update_attack, _move<br/>combat.cast"] --> E
    S["Other sources<br/>AbilityDef.effects, AttackDef, PowerupDef.effects,<br/>LiveZone, LiveProjectile.on_hit, Simulation.schedule"] --> E
    E["Effects: combat.run_effect(effect, CastContext)<br/>Damage, Heal, ApplyStatus, Stun, Pull, Dash, ..."] --> W
    W["World state<br/>Unit.health, Unit.statuses, positions,<br/>Simulation.projectiles, zones"] --> V
    V["Events in combat.damage and combat.cast<br/>attack_hit, ability_hit, damaged, kill, cast"] -->|combat.fire_triggers| T
    T["Triggers<br/>Status.definition.trigger"] -->|"run_effects with CastContext(triggered=True)"| E
    V --> G["GameServer<br/>_handle_deaths_and_respawns, snapshots"]
```

- **Intents** are a move goal, an attack target or a cast request. Who decided them does
  not matter: `GameServer._apply_input` turns a player's `CastOrder` into a `CastCommand`,
  and `minions.think` sets a knight's `attack_target` directly.
- **State gates actions:** in `Simulation._act`, a dashing unit only carries on with its
  dash (`combat.update_dash`), and a stunned one (`Unit.stunned`) skips its turn but keeps
  its intents.
- **Effects** are the one vocabulary for change. Every source runs its list through
  `combat.run_effects`, with a `CastContext` that says who runs it (`caster`, `team`) and
  who it aims at (`target`).
- **Statuses** are where time lives: `Unit.statuses`, checked every tick by
  `combat.update_statuses`.
- **Events** come out of `combat.damage` and `combat.cast`, and `combat.fire_triggers`
  turns them back into effects. That loop is one level deep.

## 2. Stats: computed when read, never stored

`Unit.stat(name, base)` works a stat out from the base value and every `Modifier` in the
unit's statuses, each time the game uses it:

```
value = (base + every flat) × (1 + every percent / 100) × every multiplier
```

Nothing is added to or taken from a stored number, so a `Status` that ends needs no undo
step: once it is out of `Unit.statuses`, it no longer counts.

In data, a modifier is a short string, parsed by `effects._modifier` into a `Modifier`.
`"+20"` is flat, `"+40%"` or `"-30%"` is a percent, and `"x0.7"` is a multiplier. A plain
number counts as flat.

```toml
modifiers = { move_speed = "+40%", max_health = "+100", damage_taken = "x0.8" }
```

| Stat | Base | Read in |
|---|---|---|
| `move_speed` | `Unit.speed` | `Unit.current_speed()`, used by `Simulation._move` for every unit |
| `attack_damage` | `AttackDef.damage` | `combat._release_attack` |
| `attack_speed` | 1 | `combat.update_attack`: the interval is `AttackDef.interval / attack_speed` |
| `attack_range` | `AttackDef.range` | `combat.update_attack` |
| `max_health` | `Unit.base_max_health` | `combat.update_max_health` |
| `health_regen` | `Unit.health_regen` | `combat.update_statuses` |
| `damage_dealt` | 1 | `combat.damage`, for the attacker |
| `damage_taken` | 1 | `combat.damage`, for the target |

- **Max health** is the one stat that is also kept on the unit, in `Unit.max_health`,
  because snapshots and the health bar need it. `combat.update_max_health` updates it
  whenever a status is added, ends or runs out of charges. A raise adds the same amount of
  health, so +100 max health is +100 health now. A drop only caps health, so losing the
  buff never deals damage.
- **Example:** Overdrive (`x1.6`) and Ripple's slow (`x0.7`) together give Hooker
  3.5 × 1.6 × 0.7 = 3.92 cells per second.
- **The HUD flags** come from the same modifiers: `GameServer._flags` sets `UNIT_SLOWED`
  for any `move_speed` change below 1, and `UNIT_HASTED` for any above 1.

## 3. Triggers: one mechanism for on-hit, procs and passives

A `StatusDef` can carry a `Trigger`: effects that run when something happens to the unit
holding the status. On-hit effects, item procs and passives are all this one thing, with
a different duration and charge count.

```toml
[[effects]]
type = "status"         # parsed by effects.parse_status into ApplyStatus(StatusDef(...))
id = "leech"            # optional: StatusDef.id, the same id is the same status
name = "Leech"          # optional: StatusDef.name, shown above the ability panel
duration = 20           # leave out: until removed (math.inf)

  [effects.trigger]     # StatusDef.trigger = Trigger(...)
  when = "attack_hit"   # Trigger.when: attack_hit, ability_hit, damaged, kill, cast
  charges = 0           # Trigger.charges: 0 or left out = every time; 1 = once, then it ends
  on = "self"           # Trigger.on_self: "other" (default) or "self"

    [[effects.trigger.effects]]   # Trigger.effects
    type = "heal"
    amount = 25
```

| `when` | Fires when the holder... | Raised in | The other unit is |
|---|---|---|---|
| `attack_hit` | lands a basic attack (melee hit, or its bolt arriving) | `combat._hit_triggers` | the unit hit |
| `ability_hit` | deals ability damage to an enemy | `combat._hit_triggers` | the unit hit |
| `damaged` | takes damage from anything but a trigger | `combat._hit_triggers` | the attacker |
| `kill` | kills an enemy | `combat._hit_triggers` | the unit killed |
| `cast` | casts an ability, after its effects | `combat.cast` | the holder |

`combat.fire_triggers(sim, holder, when, other)` does the work:

- It goes through `holder.statuses` in the order they were added, and runs each `Trigger`
  whose `when` matches.
- **Charges:** if `Trigger.charges` is set, `Status.charges` counts down; at 0 the status
  is removed.
- **Aim:** the effects land on `other`, or on the holder if `Trigger.on_self` is set or
  there is no other unit.
- **Credit:** they run in a `CastContext` whose `caster` is the holder, so the holder gets
  the credit and its team decides who is an enemy.
- **No chains:** that `CastContext` has `triggered=True`. Damage it deals goes through
  `combat.damage` with `via="trigger"`, which fires no triggers. Projectiles and zones made
  by trigger effects carry the flag on (`LiveProjectile.triggered`, `LiveZone.triggered`).
  Thorns against thorns hits back once.

The same shape covers everything we discussed:

| Thing | Duration | Charges | Example |
|---|---|---|---|
| Empowered attack | short | 1 | Power Punch: the next hit within 5 s deals 50 and stuns 0.75 s |
| Timed proc buff | 20 s | 0 | Leech power-up: every hit heals 25 |
| Item passive | none (while held) | 0 | "Every hit burns", not built yet |
| Hero passive | none (from spawn) | 0 | "Heals on kill", not built yet |

Power Punch in data is a `ResetAttack` plus this status:

```toml
[[effects]]
type = "reset_attack"   # ResetAttack: the next punch can start at once

[[effects]]
type = "status"
name = "Power Punch"
duration = 5
  [effects.trigger]
  when = "attack_hit"
  charges = 1
    [[effects.trigger.effects]]
    type = "damage"
    amount = 50
    [[effects.trigger.effects]]
    type = "stun"
    duration = 0.75
```

How a status lands, in `combat`:

```mermaid
flowchart LR
    R["run_effect<br/>ApplyStatus"] --> T{"_status_target:<br/>CastContext.target,<br/>else the caster"}
    T -->|"a structure, and the effect is an enemy's"| X[ignored]
    T --> AP["_apply_status"] --> AS["add_status(unit, StatusDef, source)"]
    AS -->|"same key, stacking = refresh"| RF["restart the Status:<br/>until, shield, charges, source"]
    AS -->|"new, or stacking = stack"| NW["append a Status<br/>to Unit.statuses"]
    RF --> MH["update_max_health"]
    NW --> MH
```

A status's key is `StatusDef.id` if it has one, else the `StatusDef` itself. That is why
Ripple's zone, which puts its slow on every 0.25 s, keeps refreshing one slow instead of
stacking many.

## 4. Damage goes through one pipeline, with events at the end

No code lowers health directly. A fireball, a basic attack, a burn tick and a thorns hit
all call `combat.damage(sim, target, amount, source, via)`, so a stat or a shield works the
same against all of them.

```mermaid
flowchart TB
    IN["combat.damage(target, amount, source, via)<br/>from _hurt (Damage effects), _release_attack and _hit (attacks),<br/>update_statuses (DamageOverTimeStatus)"] --> SC
    SC["Scale<br/>× attacker.stat('damage_dealt') × target.stat('damage_taken')"] --> RC
    RC["Record the attacker<br/>Unit.damaged_by[source] = sim.time"] --> SH
    SH["Shields soak first<br/>each Status.shield, oldest first;<br/>_used_up drops shield-only statuses"] --> HP
    HP["Health goes down<br/>Unit.health; a DummyDef unit stops at 1,<br/>anything else at 0 goes to combat.kill"] --> Q
    Q{"via == 'trigger'?"} -->|yes| STOP["Stop: no events"]
    Q -->|no| EV
    subgraph EV["combat._hit_triggers, in this order"]
        E1["1. target: damaged"] --> E2["2. attacker, if an enemy:<br/>attack_hit (via attack) or ability_hit (via ability)"] --> E3["3. attacker: kill, if the target died"]
    end
```

- **Modifiers come before shields**, so `damage_taken = "x0.8"` also makes a shield last
  longer.
- **Events come after the hit is done**: when a trigger reads the target, it sees its
  health after the hit, and whether it died.
- **`Via`** says what made the hit. `"attack"` comes from `combat._release_attack` (melee)
  and `combat._hit` (a bolt with `LiveProjectile.attack_damage`). `"ability"` comes from
  `combat._hurt`. `"dot"` comes from `combat.update_statuses`: a burn fires `damaged` for
  its victim, but no on-hit for its caster. `"trigger"` is used for any hit made inside a
  `CastContext` with `triggered=True`.
- **`combat.kill`** clears the path, orders, DoTs, stun and every status, and puts
  `Unit.max_health` back to `Unit.base_max_health`.
- **Healing** (`Heal`, in `combat._apply_status`) has its own, shorter path: it is capped
  at `Unit.max_health` and raises no events yet.

## 5. Power-ups as map objects

A power-up is not a `Unit`: it has no health and can't be hit. It is a `LivePowerup` with a
timer, and taking it runs `PowerupDef.effects` on the hero, the same `Effect` types an
ability uses. So a power-up can do anything an ability can, with no new code.

```mermaid
flowchart LR
    M["Map loads<br/>map_data.PowerupSpot from [[powerups]]"] -->|"Simulation.__init__ builds a LivePowerup,<br/>ready_at = PowerupDef.first_spawn"| W
    W["Waiting<br/>sim.time < ready_at:<br/>not drawn, not in snapshots"] -->|timer ends| U
    U["Up<br/>sent as PowerupState,<br/>drawn by Renderer._powerup"] -->|"a living hero touches it<br/>Simulation._pick_up_powerups"| T
    T["Taken<br/>run_effects(PowerupDef.effects),<br/>a Visual.PICKUP burst"] -->|"ready_at = sim.time + PowerupDef.respawn"| W
```

- **Who takes it:** `Simulation._pick_up_powerups` looks for a living unit with `hero` set,
  within `PowerupDef.radius` (0.6 by default) plus its own radius. Minions and dead heroes
  walk past it. If two heroes touch it on the same tick, the older unit takes it.
- **How it runs:** as a `CastContext` with the hero as both caster and target, so
  `ApplyStatus` and `Heal` land on the hero, and the hero gets the credit for any trigger.
- **What players see:** a `Visual.PICKUP` burst where it was taken. Each named status
  goes to its holder in `SelfState.statuses` as a `StatusState` (built in `GameServer._me`,
  at most 8), and `hud._status_row` draws a chip for it with the time left.
- **Where it comes from:** `data/powerups/<kind>.toml`, read into a `PowerupDef` by
  `game_data._powerup` (name, colour, radius, respawn, first_spawn, effects). A map places
  them with `[[powerups]]`, and `Simulation` raises `ValueError` for an unknown kind.
- **On the wire:** `Snapshot.powerups` is a tuple of `PowerupState(id, kind, pos)` for the
  spots that are up. The client reads them with `SnapshotBuffer.powerups()` and hands them
  to `Renderer.powerups`.

| Power-up | Effects | Respawn | First spawn |
|---|---|---|---|
| Health pack | `Heal` 150, then a status "Mending": +20 `health_regen` for 5 s | 35 s | at start |
| Haste | a status "Haste": +40% `move_speed` for 10 s | 60 s | at start |
| Leech | a status "Leech" for 20 s, with an `attack_hit` trigger, `on = "self"`: `Heal` 25 | 75 s | 30 s |
| Fury | a status "Fury": +25% `damage_dealt` and +30% `attack_speed` for 20 s | 90 s | 60 s |

On the Sky Bridge, Fury, the health pack and Haste sit on the middle line of the map, so
both teams are as far from each one. The Training map has all four in a row.

## 6. Where it all sits in a tick

`GameServer.step` runs `Simulation.step` 30 times a second. Each stage below runs over
every unit, lowest id first. Triggers have no stage of their own: they fire inside
whichever stage the hit, cast or kill happens in.

| # | Stage | Code | Triggers that can fire |
|---|---|---|---|
| 1 | Commands become intents; a cast runs at once | `Simulation._apply`, `combat.cast` | `cast`, and any from its hits |
| 2 | Minion waves spawn, old corpses are removed | `minions.update_waves` | |
| 3 | Statuses: health regen (`health_regen`), resource regen, burns tick, expired statuses end, max health follows | `combat.update_statuses` | `damaged` (burns) |
| 4 | Delayed effects that are due (Ember Rain, Overheated) | `Simulation._scheduled`, `combat.run_effects` | from their hits |
| 5 | Each unit's turn: dash, stun check, think, attack, walk | `Simulation._act` | `attack_hit` (melee) |
| 6 | Minions push apart | `minions.separate` | |
| 7 | Power-up pick-ups | `Simulation._pick_up_powerups` | |
| 8 | Orbs, then zones, then projectiles | `combat.update_orb`, `combat.update_zone`, `combat.update_projectile` | `ability_hit`, `attack_hit` (bolts) |
| 9 | Deaths: kills and assists scored, respawn timers started | `GameServer._handle_deaths_and_respawns` | |
| 10 | Snapshots: units, power-ups that are up, and each player's own named statuses | `GameServer._me`, `_encode_snapshot` | |

Consequences worth knowing:

- A cast lands before anyone moves this tick.
- A burn can kill a hero before that hero acts.
- A stun cast this tick already blocks the target's turn this tick.
- A trigger's stun lands mid-stage: a Power Punch in Hooker's turn already stuns a unit
  with a higher id for its own turn.
- When two units would trade killing blows on the same tick, the older one hits first and
  the other never swings.

## What comes next

Items are the next user of this system: an item is a list of `StatusDef`s with no
duration, added while it is held and removed when it is sold. Nothing in the simulation
needs to change for that; the shop, gold and inventory do.

- [ ] Items: data format, gold from kills and minions, a shop on the map
- [ ] Hero passives: statuses a hero starts with, from its data file (`HeroDef`)
- [ ] Silence and root as statuses (no casting, no walking), so crowd control is data too
- [ ] A `stacking = "ignore"` option, if a power-up should do nothing while you already
  have it

Open questions:

- Should Fury and Leech be visible to enemies (a glow on the hero), or only on your own HUD?
- Do power-ups need a team-wide announcement when Fury is taken, like a rune?
