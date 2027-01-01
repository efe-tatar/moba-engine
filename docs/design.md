# MOBA – Design Document

A small MOBA to play with friends, LAN first and on a hosted server later.
Written in Python with no game engine: we write the engine ourselves.

---

## 1. Principles

- **The server decides everything.** The server is the only one that simulates the game. Clients send *commands* (move here, cast this, buy that) and draw what the server tells them.
- **Separate programs.** `server` and `client` are different executables. Both use the `shared` package, which never imports any rendering code.
- **Built for the internet from day one.** Packet loss, latency, timeouts, protocol version checks and reconnecting are handled from the start. If it works over the internet, it works on LAN.
- **Content lives in data files.** Heroes, abilities, items, power-ups, maps and game modes are TOML files that the engine reads.
- **No assumption of two teams.** Any number of teams, of any size, with different sizes allowed. Every check is `a.team != b.team`.

---

## 2. Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.13 |
| Project and packages | uv |
| Window and input | glfw (key codes are physical key positions) |
| Graphics | moderngl + our own GLSL shaders |
| Math | numpy, pyglm |
| Networking | `socket` from the standard library, UDP, non-blocking |
| Message format | `struct` for frequent messages, msgpack for rare ones |
| Data files | TOML (built-in `tomllib`) |
| Code quality | ruff, pyright (strict), pytest |
| Sound (later) | to be decided (`pygame.mixer` or a small audio library) |

The **server** depends only on `shared`, the standard library and numpy.

### Repo layout

```
shared/    simulation, grid map, pathfinding, vision, entities, protocol, data loading
server/    network layer, lobby, fixed-tick loop around the simulation
client/    window, input, renderer, UI, interpolation, lobby screens
data/      heroes/, abilities/, items/, powerups/, maps/, modes/
docs/
tests/
```

---

## 3. World

- **Flat 2D grid** for all game logic: movement, pathfinding (A*), collision, line of sight.
- **Coordinates:** 1 cell = 1 world unit. Cell `(x, y)` covers the square `[x, x+1) × [y, y+1)`. Row 0 of a layout is `y = 0`. Outside the grid counts as wall. The client maps `y` to 3D depth.
- **Cell types:** `.` floor, `#` wall (blocks movement and sight), `~` void (blocks movement but not sight), `o` obstacle (blocks movement only; projectiles fly over it, for example turret bases).
- Units have **float positions** on the grid plane and a radius for collision (below 0.5, so they fit through 1-cell corridors).
- **Pathfinding:** A* on the grid in 8 directions, without cutting past wall corners. The path is then shortened to straight segments the unit's circle can travel. A goal inside a wall moves to the nearest walkable cell. An unreachable goal is replaced by the closest point the unit can reach.
- **Height is visual only**: blocks, steps and decorations exist only in the client's meshes.
- Graphics are blocky, high-angle voxel dioramas with textured cubes, warm sun, lanterns and a misty void below.
- The map file contains:
  - the grid cells: floor, wall, void, obstacle, and later bushes
  - `teams`: how many teams players are split into (0 = free-for-all)
  - spawn points, each for one team or for anyone
  - structures (`[[structures]]`: kind, team, position), such as turrets
  - training dummies (`[[dummies]]`: kind, team, position), on open floor
  - lanes (`[[lanes]]`: `points`, a list of `[x, y]` points from team 0's end to team 1's), on two-team maps only. Minions walk lanes in straight lines, so every stretch between two points must be clear of walls and obstacles, with 0.4 cells to spare on each side
  - minion waves (`[minions]`: `kind`, `first_wave` and `every` in seconds, `per_wave` from 1 to 12), on a map with lanes
  - three optional **visual layers**, each the size of the layout, that only the client reads:
    - `heights`: the surface level of each cell, in blocks
    - `materials`: what each cell is made of (grass, cobblestone, planks, ship deck, dark wood, stone brick, crates, logs, cabin)
    - `decor`: a prop per cell (lanterns, brazier, barrels, half steps, support pillars, masts, ship's wheel, bowsprit, rock spires in the void, team banners). Masts and wheels turn to match the ship they stand on.
  - `void`: what the void looks like, `"sky"` (the default) or `"water"`. This changes only the look; the rules are the same.
  - later: shop points and power-up spawn points
  - which game types the map supports (normal and/or arena)
- The client adds railings along every walkable edge that drops into the void, tapers the underside of islands and hulls, and scatters sparkles in the abyss.
- On a water map the client draws an animated pixel-art sea: waves in flat colour bands, foam around hulls and rocks, sun glints, and shadows and lantern light on the water. Hulls, rafts and rocks go down into the sea; planks (gangplanks) hang above it.
- **Sky Bridge** (`sky_bridge`, the default map) is a two-team map with power-ups: a fort at each end, a plank bridge with two turrets per team, an open stone plaza in the middle, and a docked ship you can walk onto from the plaza. One straight lane runs from fort to fort, a cell and a half beside the turrets; a wave of 6 knights leaves each fort at 10 s, then every 25 s.
- **Shipyard** (`shipyard`) is a two-team water map with four ships moored in a ring. Each ship's bow is tied to the next ship's side by a gangplank, and a raft with a brazier sits in the middle, joined to every ship by a narrow plank. Teams spawn on opposite ships. The layout is the same under a quarter turn, so a four-team variant would also be fair.
- **Ruins** (`ruins`) is a dense free-for-all arena: a ruined courtyard on a floating island, crowded with short walls and crate stacks that block sight, barrels to shoot over, and small pits. It has 8 spawns and is the same under a quarter turn, so no spawn is better than another.

---

## 4. Players, units, teams

- A **player** is a connected person. They have an id, a name, a team, gold, an inventory and a score.
- A **unit** is something in the world: a hero, minion, turret, mob or projectile. A player *controls* at most one hero unit.
- Keeping these two separate is what makes hero switching possible: the old hero unit is removed and a new one is created for the same player. Gold and items stay with the player.
- **Teams:** a team is an id. Free-for-all means each player has their own team. On team maps the server puts each new player in the smallest team, and they spawn and respawn at their team's spawns.
- **Structures** (`data/structures/`) are units that never move: health, a radius and an optional basic attack. A turret stays on its target while that target stays in range. For a new one it takes an enemy hero who just hurt an allied hero in range, else the nearest minion, else the nearest hero. An ally's call for help also pulls it off its current target. Structures cannot be stunned, slowed or pulled. A destroyed structure stays as a wreck.
- **Training dummies** (`data/dummies/`) are for trying heroes out. A dummy never moves on its own and cannot die: its health stops at 1. It can be hit, slowed, stunned and pulled like a hero, and turrets ignore it. Once nothing has touched it for `reset_after` seconds, it heals to full and goes back to its spot. The Training map has one dummy for each team.
- **Minions** (`data/minions/`: health, radius, speed, `sight`, `leash` and a basic attack) come out of both ends of every lane in waves, one after another, and walk the lane in single file towards the enemy's end. A minion heads for the point of the lane one cell past the closest one, so it keeps to the line and, after a fight, a pull or a push, walks straight back onto it. It waits while the minion ahead of it is closer than 0.9 cells. A minion locks onto the first enemy that comes within `sight` and fights it until it dies or gets more than `leash` cells away; then it walks back onto its lane and on. It goes for enemy minions first, then structures, then heroes; a minion locked onto a hero switches as soon as an enemy minion or structure comes within sight. If an enemy hero hurts an allied hero nearby (in the last 1.5 s, within 1.5 × sight), the minion drops what it is doing and goes for that hero. Minions push each other apart; fighting ones push partly sideways, so a column that meets the enemy fans out around it instead of queueing. Dead minions are removed after 3 s. The first minion is the **Knight**: a small armoured soldier with a sword, a shield and a tabard in its team's colour.

---

## 5. Abilities, items, power-ups

- A unit has **ability slots**. The default is 4 (QWER positions), and the count is set in data.
- The hero's data file fills the slots when the hero spawns. Items, power-ups and buffs can **replace what is in a slot at runtime**.
- An ability is defined in data as a **combination of building blocks**: projectile, dash, area, damage, heal, apply buff/debuff, summon, and so on. Adding a new building block needs code. Adding a new ability normally does not.
- **No levels and no XP.** All power comes from **items** (bought with gold) and **power-ups** (picked up in the world).
- **Statuses** (buffs and debuffs) live on a unit for a while and change its stats, carry a shield, or wait for something to happen (a trigger). Abilities, power-ups and, later, items all give statuses. See [Statuses](#statuses) below.
- **Quick cast:** pressing an ability key casts it immediately towards the cursor. Targeting indicators will come later; each ability already records its range and shape.
- **Basic attacks:** right-clicking an enemy chases it until in range, then attacks at the hero's attack speed. Ranged attacks are projectiles that follow their target. Any move order cancels the attack.
- **Damage:** one damage type for now.
- **Death:** a dead hero respawns after a timer (5 s for now; later set by the game type).

### Resources

Resources are generic. A **resource type** (`data/resources/*.toml`) has a name and a bar colour. Each hero lists the resources it has, with its own `max`, `regen` (negative values make it decay) and `start`. Heroes can have mana, energy, nothing, or resources unrelated to ability costs (heat, stacks...). Ability costs name the resource, for example `cost = { mana = 50 }`. **Health** stays separate because it decides death.

### Building blocks (current)

| Effect | What it does |
|---|---|
| `projectile` | Flies in the cast direction; stops at the first enemy or passes through (`pierce`). Walls stop it, void does not. Runs `on_hit` effects. |
| `area` | Circle or cone, at the target point, around the caster or around the caster's orb (`at = "target" / "caster" / "orb"`). Runs its effects on every enemy inside. |
| `zone` | An area that stays for `duration` (at the same places as `area`) and, every `interval`, runs `allies` effects on allies inside (the caster included) and `enemies` effects on enemies inside. Short status durations make them wear off soon after leaving. |
| `orb_move` | Sends the caster's orb flying to the target point, where it stays. |
| `orb_attach` | Sends the caster's orb to the ally nearest the target point (else to the caster), where it sticks; its `effects` run on that ally. |
| `shield` | Short for a status with `shield = amount`: absorbs that much damage before health does, for `duration`. Shows as a white segment on the health bar. |
| `dash` | Moves the caster in a straight line to the target point; walls and void stop it. |
| `delay` | Waits, optionally shows a warning circle, then runs its effects. |
| `damage` | Instant damage. |
| `damage_over_time` | Total damage spread over a duration (burning...). |
| `pull` | Drags the target to the caster's side, or with `toward = "center"` (inside an area) to the area's centre. The target can't act while being dragged, and its move order is cancelled. Walls stop a pull; the void does not. A unit that stops over the void is put on the nearest floor, so nobody falls off the map. |
| `speed` | Short for a status with `modifiers = { move_speed = "x<multiplier>" }`, for `duration`. |
| `stun` | The target can't move, attack or cast for a while. It keeps its orders and carries on afterwards. |
| `status` | Puts a status on the unit (see below). |
| `heal` | Gives back `amount` health, up to the maximum. |
| `restore` | Gives back `amount` of a `resource`, up to its maximum. |
| `reset_attack` | Makes the next basic attack available right away. |

**Who an effect applies to:** inside `on_hit` or `area`, effects hit the unit concerned. At the top level of an ability, `stun`, `status`, `heal`, `restore` and `reset_attack` apply to the caster, and damage needs a target. Chains such as "fast, then slow" use `delay`. Structures ignore stuns and statuses from enemies.

### Statuses

```toml
[[effects]]
type = "status"
id = "haste"            # optional: the same id is the same status, wherever it comes from
name = "Haste"          # optional: shown above your ability panel while you have it
duration = 10           # leave out: until removed
stacking = "refresh"    # default; "stack" adds a copy each time
modifiers = { move_speed = "+40%", max_health = "+100", damage_taken = "x0.8" }
shield = 0              # damage it soaks up before health

  [effects.trigger]     # optional
  when = "attack_hit"   # attack_hit, ability_hit, damaged, kill, cast
  charges = 1           # 0 or left out: every time, until the status ends
  on = "other"          # "other" (the unit hit, the attacker, the one killed) or "self"
    [[effects.trigger.effects]]
    type = "damage"
    amount = 50
```

- **Stats** a status can change: `move_speed`, `attack_damage`, `attack_speed`, `attack_range`, `max_health`, `health_regen`, `damage_dealt` and `damage_taken`. Each stat is worked out when it is used: (base + every flat) × (1 + every percent) × every multiplier. `attack_speed`, `damage_dealt` and `damage_taken` start at 1. Nothing is stored, so a status ending needs no undoing. Raising max health adds the same health; lowering it only caps health.
- **Applying a status again** restarts it: its time, shield and charges. A status without an `id` counts as the same as any other from the same piece of data, so a zone ticking a slow never stacks it. `stacking = "stack"` adds a copy instead.
- **Triggers** run their effects as the unit holding the status, at the moment the event happens. Effects run by a trigger never fire triggers themselves, so procs can't chain. The holder gets the credit.
- **Damage** always goes through the same steps: the attacker's `damage_dealt`, the target's `damage_taken`, shields (oldest first), health. Then triggers fire: the target's `damaged`, the attacker's `attack_hit` or `ability_hit`, and `kill` if it died. Burns fire `damaged` only.
- Power Punch is a status whose trigger waits for the next `attack_hit`, with 1 charge. Overdrive is two statuses, the second one delayed.

### Power-ups

A power-up (`data/powerups/*.toml`) lies on the map until a living hero walks over it. Its `effects` then run on that hero, and it comes back `respawn` seconds later. It first appears `first_spawn` seconds into the game (default 0). Maps place them with `[[powerups]]` (kind, x, y). They are drawn as a gem in their `color`, turning above a small stone with a glow around it.

| Power-up | Effect | Back after | First at |
|---|---|---|---|
| Health Pack | heal 150, then +20 health regen for 5 s | 35 s | start |
| Haste | +40% move speed for 10 s | 60 s | start |
| Leech | every basic attack that lands heals 25, for 20 s | 75 s | 30 s |
| Fury | +25% damage dealt and +30% attack speed for 20 s | 90 s | 60 s |

The Sky Bridge has a Health Pack and Haste at the two ends of the plaza and Fury on the ship's deck. The Training map has one of each.

Data files are checked strictly: unknown keys, wrong types and references to missing abilities or resources are errors that name the file and the place.

### Heroes

Balance, roughly: Hooker is the tank who has to walk in (780 health, melee, a 13 s hook); Yusuf hits hardest from range but is the most fragile per range (580 health, 5.5 range); Büşra (560 health) trades damage for control and shields. Ultimates have 45 to 55 s cooldowns. A turret (3000 health) hits for 140 every 1.2 s, so diving one under fire costs a hero most of their health in a few seconds. A knight (300 health, 20 damage per second) matters in a group, not alone.

| Hero | Id | Style | Status |
|---|---|---|---|
| **Yusuf** | `yusuf` | Fire drake pup, ranged. Q Fire Spit (projectile + burn), W Scorch (cone), E Hop (dash), R Ember Rain (delayed area). | Playable |
| **Hooker** | `hooker` | Hulking deep-sea fish with a huge anchor in his fist, melee. Q Hook (the anchor is thrown, then pulls), W Overdrive (speed boost, then a slow), E Power Punch (next attack: bonus damage + stun), R Shockwave (damage + slow around himself). | Playable |
| **Zalim Büşra** | `zalim_busra` | Sorceress with an orb, ranged. Q Fling (the orb flies to a spot and stays), W Ripple (damage around the orb, then a zone that speeds allies and slows enemies), E Guard (the orb sticks to an ally or herself and shields them), R Implosion (damage around the orb, enemies dragged to its centre). | Playable |

**Orbs.** A hero with an `[orb]` section (`leash`, `return_speed`) has an orb. It starts stuck to its owner and moves with whoever it sticks to. It flies back to its owner when she walks more than `leash` cells from it while it rests, when the ally holding it dies or wanders off that far, and when she respawns. Orbs float, so walls do not stop them. Snapshots send it like a projectile with id `ORB_ID_BASE + owner`; its visual says whether it is held (`orb_held`, drawn circling the holder) or not (`orb`).

---

## 6. Game types

The **game type** is a set of rules. It is defined in data and combined with a map that supports it.

| Rule | Normal | Arena |
|---|---|---|
| Teams | always 2 | any number of teams, or free-for-all |
| Spawn | team spawn | team spawn when in teams; **random spawn** in free-for-all |
| Respawn | after a timer | after a timer |
| Hero switching | no | yes, **at spawn or while dead** |
| Shop | at your team's spawn | a few fixed shop points, set by each map |
| Gold | yes | yes |
| Win condition | to be decided | to be decided |

All of these are **separate rule switches**, not code written for one mode. A new mode is a new combination in a data file.

---

## 7. Lobby and match flow

One server program = **one lobby**. It runs **one match at a time**, and players go back to the lobby when the match ends.

1. **Finding a server:**
   - LAN discovery: the client sends a UDP broadcast, and servers reply with their name, player count, game type and map.
     - Built: every 2 s the start menu broadcasts a `ServerQuery(nonce)` to port 27015 (and sends one to 127.0.0.1, since broadcasts do not always loop back). A server answers with `ServerInfo(nonce, instance, protocol version, name, map, players, max players)`, without joining. The nonce times the answer (ping). The random `instance` lets the client list a server heard at two addresses only once. A server that stops answering for 6.5 s leaves the list; one with another protocol version is shown greyed out.
     - Asking never creates a client on the server, so querying is cheap and safe to answer.
   - Typing an IP and port directly.
   - Later: a list fetched from a master server.
2. **Joining:** handshake (protocol version, player name), then the player enters the lobby.
3. **Lobby:**
   - The **lobby leader** is the first player to join. If the leader leaves, the role goes to the next player.
   - The leader chooses the **game type** (normal / arena), **teams or free-for-all**, the **number of teams** (normal is always 2; arena can have up to one team per player), and the **map**, from the maps that support the chosen type.
   - Players **move themselves between team slots** and **pick a hero**.
   - Players mark themselves **ready**, and the leader starts the match.
4. **Match:** loading, then play, then the end screen.
5. Back to the **lobby** with the same settings.

The **server is its own program**. On LAN, one friend runs it next to their own client.

---

## 8. Network and simulation

- **Server tick rate: 30 Hz**, with a fixed timestep. One loop owns all game state, and no threads touch the game logic.
- **Client to server:** commands with a sequence number (move to a point, cast a slot at a point or target, stop, buy an item, switch hero, lobby actions).
  - Each order has a sequence number. Every input packet (about 30 per second) carries
    all orders the server has not confirmed yet, and each snapshot says the last one it
    applied. The server applies each number once, in order, so orders are reliable and
    ordered without a separate reliability layer.
  - Input packets also act as the heartbeat.
  - **Ping:** each input carries the client's clock in ms. Each snapshot echoes the newest one it got, and how long the server had held it. The client's ping is the time since that stamp minus the hold, smoothed.
- **Server to client:** a **snapshot every tick** of what that client is allowed to see. Snapshots are not resent; a newer one replaces any that were lost. *Current:* the full state every time (up to about 60 units fit in one packet). *Later:* only what changed since the last snapshot the client confirmed (`ack_tick`).
- **Packets** stay under 1200 bytes and start with a magic value. Malformed packets, including NaN or infinite numbers, are dropped and never crash the server.
- **Map check:** the server sends the map id and a hash of its contents. The client loads its own copy and refuses to play if the hashes differ.
- **The client smooths movement** by showing positions slightly in the past (about 100 ms) and interpolating between snapshots. There is little prediction: only instant visual feedback such as the click marker and the hero turning.
- **Fog of war:**
  - The server computes vision **per team**: a radius around each unit, with walls blocking line of sight. It uses numpy and may run at around 10 Hz instead of every tick.
  - **Enemies you cannot see are never sent to your client.**
  - The client draws fog from the visibility grid it receives.
- **Connection:** heartbeats, a timeout, the protocol version checked during the handshake, and reconnecting during a match if possible.

---

## 9. Client controls

- **Right-click to move**, **QWER-position keys** for the 4 ability slots.
- **Free camera**: edge scrolling, arrow keys, mouse-wheel zoom. The **Y-position key** toggles locking the camera on your hero, and **holding Space** centres it.
- **Holding right-click** keeps updating the move target.
- **Attack-move:** the A-position key, then left-click. On an enemy it attacks that enemy; on the ground the hero walks there and, on the way, fights the nearest enemy that comes within 3 cells (edge to edge) or its attack range if longer. It lets go of an enemy that gets 2 cells further than that, and walks on once the fight is over. A red ring at the cursor and one around the hero show the order is waiting; right-click, Esc, S or an ability key cancels it. Any move, stop or attack order ends an attack-move.
- **Keys are bound by physical position (scancode), not by character.** The key in the Q position works the same on AZERTY, QWERTY and any other layout.
- The HUD shows the **label for the player's layout** (`glfw.get_key_name`), for example "A Z E R" on a French keyboard.
- Key bindings can be changed in a settings file.
- **Start menu** (before a game): name field, hero cards with live portraits and the chosen hero's abilities, the LAN server list, an address field and Join. The camera drifts slowly along the map behind it. Esc in a game opens a pause menu (resume, leave, quit); losing the connection returns to the start menu with the reason.

---

## 9b. HUD

- Everything is drawn from one UI texture: a hand-drawn pixel font (ASCII and Turkish letters), ability icons and a white pixel for plain shapes.
- **Ability icons** are 16x16 pixel art in `data/icons/<ability id>.toml` (a palette and one character per pixel). Ability files have a `description` for the tooltip.
- **Bottom panel:** a live 3D portrait of your hero, the four abilities with the key label for your keyboard layout, a clockwise cooldown sweep with the seconds left, the cost under each slot (dimmed when you cannot pay it), and health and resource bars with numbers. Hovering an ability shows its name, cost, cooldown and description.
- **Top:** team kills either side of the game clock (or just the clock in free-for-all), your K/D/A, and a kill feed that fades after a few seconds.
- **Top left:** your ping, with a green, yellow (60 ms and up) or red (120 ms and up) square. After 1 s without a word from the server it says so in red; at 5 s the client gives up.
- **Over units:** player names above health bars (green you, blue allies, red enemies). Bars have a notch every 100 health (500 on structures), and the chunk just lost stays pale for a moment, then drains. "Stunned" or "Slowed" shows under the bar.

## 9c. Readability

The battlefield follows a contrast order: quiet ground, clear characters, bright effects.

- **Ground:** floor textures keep about half their contrast, slightly darker and less saturated. Decorative fire glows less than spells.
- **Heroes** wear their own colours (Yusuf orange, Hooker mustard), so you can tell who is who. The team shows in the ring under your hero and in the health bar colour.
- **Hover:** the unit under the cursor gets a rim: red for an enemy, blue for a teammate. An enemy wins over a teammate, so a red rim always means "a right-click attacks this". Nothing else is outlined.
- **Hits:** a unit that takes a hit flashes white for a moment, and the damage floats up from it (red when it is you, green for heals). Small ticks such as burns pool into one number and do not flash. All of this is worked out on the client from health changes.
- **Danger:** areas that are about to be hit pulse red and fill up until they go off. Walking within 3 cells of an enemy turret's range shows its circle, stronger as you get closer and tinted once you are inside.
- **Tab (hold):** the scoreboard, by team, with each player's portrait, hero, K/D/A and respawn timer.
- The server sends a `Scoreboard` message three times per second: every player (name, team, hero, kills, deaths, assists, respawn time) and the kills of the last few seconds. Damaging a hero up to 10 seconds before it dies counts as an assist.

---

## 9d. Animation and the model inspector

- Models are boxes with joints (`render/hero_model.py`). A `Frame` says how far each part turns about its joint, and moves the whole model (lift, lunge, tilt, tip over).
- Clips (`render/animation.py`) turn a time into a frame: idle, walk, attack, cast, stunned, death. They work on any model without naming its parts. A part that swings when walking is an arm when its joint is high, otherwise a leg; models without arms (Yusuf) lunge to attack and rear up to cast.
- In the game, heroes play them from what the server says. Each unit counts the attacks and casts it starts, and its snapshot carries the last one and that count in one byte (`UnitState.action`); when it changes, the client plays the clip. It is state, not an event, so a lost packet can't lose an animation, and a player who joins late doesn't replay old ones.
- Priority: dying, then being stunned, then an attack or a cast. During an attack or a cast the legs keep walking. Otherwise a hero walks or stands, breathing. A dead hero falls on its side, lies still, then sinks out of sight before it respawns. Structures stand still and leave their wreck.
- `uv run moba-inspect` shows heroes, structures and their wrecks, props, projectiles and every map with the game's own renderer, on an orbiting camera. Heroes and minions play every clip, with pause, frame steps, speed and team colours.

## 10. Open questions

- Win conditions for each game type (destroy the core? kill limit? time limit?).
- Arena: do heroes get fixed stats instead of progression? (Nothing to display, since there are no levels.)
- Respawn timer values.
- The list of building blocks for abilities in the first version.
- Starting gold and how gold is earned (kills, passive income, mobs).
- Bushes: in version 1 or later?

---

## 11. Build order (proposed)

1. **Skeleton:** uv project with the shared/server/client packages, ruff, pyright and pytest set up.
2. **Simulation core (shared):** grid map loaded from TOML, units, fixed tick, A* pathfinding, click-to-move. Tested without any graphics.
3. **Networking:** UDP transport, handshake, commands, snapshots. One server and several clients, shown first with a debug 2D view.
4. **Renderer:** glfw window, moderngl, blocky terrain as one mesh, instanced units, camera with lock, input bound by key position.
5. **Combat:** health, ability slots, the first building blocks, the 3 heroes, death and respawn.
6. **Fog of war:** vision computed on the server, snapshots filtered by vision, fog drawn on the client.
7. **Lobby:** LAN discovery, lobby leader, game type and team settings, hero pick, ready, start, return to the lobby.
8. **Economy:** gold, shops, items, power-ups.
9. **Game types:** the normal map and arena rules (random spawn, hero switching).
10. Polish: HUD, sounds, minimap, settings screen.
