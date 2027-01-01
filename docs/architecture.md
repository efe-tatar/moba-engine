# Architecture

How the game is put together: the three Python packages, the data they read, how the server and the clients talk, and what happens in a server tick and a client frame. For the game design itself (heroes, rules, plans), see [design.md](design.md).

## 1. The big picture

```mermaid
flowchart LR
    subgraph DATA["data/ (TOML)"]
        D1[heroes]
        D2[abilities]
        D3[resources]
        D4[structures]
        D5[maps]
        D6[icons]
    end

    subgraph SHARED["moba_shared"]
        S1[game_data / map_data]
        S2[simulation + combat]
        S3[protocol]
    end

    subgraph SERVER["moba_server (headless)"]
        V1[main: UDP socket + tick clock]
        V2[GameServer: players, rules, snapshots]
    end

    subgraph CLIENT["moba_client"]
        C1[game: window loop, menu, input]
        C2[connection + session]
        C3[interpolation]
        C4[render: 3D world]
        C5[hud / menu: 2D overlay]
        C6[inspector]
    end

    DATA --> S1
    S1 --> S2
    V2 --> S2
    V2 --> S3
    C2 --> S3
    C1 --> C2 --> C3 --> C4
    C1 --> C5
    C6 --> C4
    V1 <-- "UDP 27015: orders in, snapshots out" --> C2
    D6 --> C5
```

- **The server is the only authority.** It runs the simulation; clients send orders ("move here", "cast Q at this point") and draw what the server sends back. A client never decides what happens.
- **`moba_shared`** holds everything both programs must agree on: the game data loaders, the map format, the simulation and its rules, and the network protocol. It never imports anything graphical.
- **`moba_server`** is headless: a socket, a fixed-rate clock and the game server logic.
- **`moba_client`** is the 3D game: start menu, window, input, renderer and HUD. It contains two extra tools: `moba-inspect` (the model inspector) and `moba-debug-client` (a 2D top-down view for testing the server).

## 2. Packages and modules

```mermaid
flowchart TB
    subgraph shared["moba_shared"]
        constants
        geometry
        grid
        data_reader
        effects
        game_data
        map_data
        units
        commands
        pathfinding
        combat
        simulation
        protocol
    end
    game_data --> effects --> data_reader
    game_data --> data_reader
    map_data --> grid --> geometry
    simulation --> combat --> units
    simulation --> pathfinding --> grid
    simulation --> game_data
    simulation --> map_data
    simulation --> commands
    protocol --> constants
```

### moba_shared

| Module | What it does |
|---|---|
| `constants` | Values both sides must agree on: protocol version (10), tick rate (30 Hz), default port (27015). |
| `geometry` | `Vec2` and 2D math on the ground plane. |
| `grid` | The flat cell grid all game logic runs on: floor, wall, void, obstacle. Collision tests for circles. Height does not exist here. |
| `data_reader` | Strict TOML reading: unknown keys and wrong types are errors that say where they are. |
| `effects` | Ability building blocks (`damage`, `projectile`, `area`, `dash`, `pull`, `orb_move`, `zone`, `status`, `heal`...) parsed from data, and statuses: stat modifiers, shields, triggers. |
| `game_data` | Loads `data/`: heroes, abilities, resources, structures, dummies, minions, power-ups. One `GameData` object. |
| `map_data` | Loads `data/maps/`: layout, spawns, structures, lanes and minion waves, power-up spots, and the visual layers (heights, materials, decor, `void` look) that only the client reads. |
| `units` | What lives in the simulation: `Unit` (heroes, structures, dummies, minions), projectiles, orbs, zones, statuses, `Action`, visual events. |
| `commands` | Orders given to units (move, stop, attack, cast, attack-move). |
| `pathfinding` | A* on the grid, then smoothing into straight lines. |
| `minions` | Minion waves and minds: spawning in rows, walking lanes, picking and dropping targets, calls for help, crowding. |
| `combat` | The rules: casting, effects, attacks, projectiles, pulls, orbs, zones, statuses and their triggers, and the one damage pipeline. |
| `simulation` | Advances the world one fixed tick at a time. Deterministic: no clock, no I/O, no randomness of its own. |
| `protocol` | Every network message and its binary encoding. |

### moba_server

| Module | What it does |
|---|---|
| `main` | Entry point (`moba-server --map --name --port`). Owns the UDP socket and the loop. |
| `tick_clock` | Fixed timestep: says when the next tick is due. |
| `game_server` | Everything else, with no sockets (bytes in, bytes out, so it is tested in memory): handshakes, players, teams and spawns, turning orders into commands, deaths, respawns and scores, LAN discovery replies, and building the snapshots. |

### moba_client

| Module | What it does |
|---|---|
| `main` | Entry point (`moba-client`). Opens the window (borderless full screen) and starts `GameClient`. |
| `game` | The window loop: start menu, pause menu, joining and leaving a game, camera control, mouse and keys, and calling the renderer and the HUD each frame. |
| `menu` | Start menu and pause menu: layout, input and drawing, with no OpenGL. |
| `settings` | Remembers name, hero and last server (JSON in the user's config folder). |
| `discovery` | Finds servers on the LAN (broadcast query, list of answers with ping). |
| `connection` | The socket, plus loading the server's map. |
| `session` | The client's side of the protocol with no sockets: handshake, reliable orders, received snapshots. |
| `interpolation` | Keeps recent snapshots and shows the world about 100 ms in the past, blending between two snapshots so movement is smooth. Produces `UnitView` and `ProjectileView`, and passes on the power-ups that are up. |
| `input` | Key bindings by physical key position (QWER is AZER on AZERTY). |
| `feedback` | Hit flashes, floating numbers and health trails, worked out from health changes. |
| `hud` | Everything drawn over the world (bars, ability panel, scoreboard, kill feed, ground decals), as a list of quads. No OpenGL, so it is tested. |
| `icons` | Ability icons: 16×16 pixel art read from `data/icons/`. |
| `inspector` | `moba-inspect`: heroes, structures, props, projectiles and maps on an orbiting camera, playing every animation. |
| `debug_view` | `moba-debug-client`: a 2D top-down test client. |

### moba_client.render

Everything here except `renderer` works without a GPU (and is tested that way).

| Module | What it does |
|---|---|
| `renderer` | Draws a frame with moderngl: shadow pass, scene pass (terrain, water, props, units, projectiles, outlines), ground decals, post-processing, then UI quads. Also draws hero portraits. |
| `camera` | The game's high-angle camera, picking the ground under the cursor. |
| `voxels` | Turns a map into a block terrain mesh: columns from the height layer, materials, tapered undersides, hulls into the sea, ambient occlusion. |
| `textures` | Procedural 16×16 pixel-art block textures in one atlas (no image files). |
| `props` | Decor built from boxes: railings, lanterns, braziers, masts, wheels, banners, sparkles. Lights for lanterns. |
| `water` | The sea on water maps: distance to the nearest hull, for foam. |
| `hero_model` | Box models for heroes and structures, and `pose_frame`, which places every part for an animation `Frame`. |
| `animation` | Animation clips (idle, walk, attack, cast, stunned, death) and `UnitAnimator`, which picks what each unit plays in the game. |
| `shadows` | The sun's shadow map. |
| `postfx` | HDR target, bloom, ACES tone mapping, colour grading. |
| `font`, `ui_atlas` | The pixel font (with Turkish letters) and the one texture the whole UI uses. |
| `shaders/` | GLSL: terrain, unit, water, outline, decal, shadow, bloom, composite, UI; `lighting.glsl` is shared (sun, shadows, lamps, fog). |

## 3. Game data

```mermaid
flowchart LR
    R[resources/*.toml] --> GD
    A[abilities/*.toml] --> GD
    H[heroes/*.toml] --> GD
    S[structures/*.toml] --> GD
    N[minions/*.toml] --> GD
    P[powerups/*.toml] --> GD
    GD[GameData] --> SIM[Simulation]
    M[maps/*.toml] --> MD[MapData]
    MD --> SIM
    MD -- "heights, materials, decor, void" --> REN[client renderer]
    I[icons/*.toml] --> HUD[client HUD]
```

- Content lives in TOML files. A hero lists its stats, resource, basic attack and four abilities; an ability lists its cost, cooldown, targeting and **effects**, which can nest (a projectile's `on_hit` effects, a `delay`'s effects).
- The server and every client load the same `data/` folder. When a client joins, the server sends a hash of the whole folder, and a client with different data refuses to play.
- A map has two halves: the **layout** (what the game logic uses: `.` floor, `#` wall, `~` void, `o` obstacle) and the **visual layers** (heights, materials, decor, sky or water), which only the client reads. Height is visual only; the game is flat.
- `items/` and `modes/` are empty for now.

## 4. Network

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    Note over C,S: UDP, port 27015, every packet starts with "MOBA" + message type
    C->>S: ServerQuery (broadcast on the LAN, every 2 s)
    S-->>C: ServerInfo (name, map, players, protocol version)
    C->>S: ConnectRequest (protocol version, name, hero)
    S-->>C: ConnectAccept (player id, unit id, map id, data hash, tick rate) or ConnectReject
    loop while playing
        C->>S: ClientInput (orders not yet confirmed), up to 30 per second, at once for a new order
        S-->>C: Snapshot every tick, 30 per second (units, projectiles, events, power-ups that are up, my abilities and named statuses, last order seen)
    end
    S-->>C: Scoreboard (when it changes)
    C->>S: Disconnect
```

- **Orders are reliable:** each has a sequence number, and the client resends them until a snapshot says the server has seen them. Snapshots are not resent; the next one replaces a lost one.
- **Snapshots carry state, not events,** wherever possible: health, flags (dead, stunned, slowed...), shields, resources, and each unit's last action and how many it has started (for animations). A lost packet loses nothing that the next snapshot does not repeat. One-off effects (explosions, warnings) come as events, repeated in 10 snapshots in a row in case some are lost.
- A packet is at most 1200 bytes. A snapshot too big for that is sent without its events, then without its projectiles too, then without dead minions, then without the newest minions until it fits. Units are packed small: positions in 1/64 of a cell and facing in 1/256 of a turn, 21 bytes for a unit with no resources. A full Sky Bridge with two waves per side fits in about 500 bytes.
- The protocol version is checked when joining (and shown in the server list). Any change to a message bumps it.

## 5. A server tick

```mermaid
flowchart TB
    A[socket: read every packet waiting] --> B[GameServer.receive]
    B --> B1[handshakes, discovery replies]
    B --> B2[orders -> commands for the player's hero]
    B2 --> C[Simulation.step, 1/30 s]
    C --> C1[apply commands: casts run now]
    C1 --> C1b[minion waves]
    C1b --> C1c[each unit's statuses: regen, burns, expiry]
    C1c --> C2[scheduled effects: delays]
    C2 --> C3[each unit: dash or pull, stun, think, attack, move along path]
    C3 --> C3b[minions push apart, heroes take power-ups]
    C3b --> C4[orbs, zones, projectiles]
    C4 --> D[GameServer: deaths, kills and assists, respawns, timeouts]
    D --> E[build one snapshot per player and send it]
```

Triggers have no stage of their own: they fire inside whichever stage the hit, cast or kill happens in, before the next unit acts. [statuses.md](statuses.md) covers statuses, triggers, the damage pipeline and power-ups in detail.

The simulation is deterministic and knows nothing about players or sockets. `GameServer` adds the rules around it (who controls which hero, teams, spawns, scores) and the network.

## 6. A client frame

```mermaid
flowchart TB
    A[glfw: poll input] --> B[game: menu, camera, orders]
    B --> C[connection/session: send orders, read snapshots]
    C --> D[interpolation: units and projectiles 100 ms in the past, power-ups]
    D --> E[feedback: hits and heals from health changes]
    D --> F[renderer.draw]
    E --> G
    F --> F1[animator: pose each hero from its flags and action]
    F1 --> F2[shadow pass from the sun]
    F2 --> F3[scene pass into an HDR target: terrain, water, props, units, projectiles, outlines]
    F3 --> F4[ground decals: rings, aims, areas]
    F4 --> F5[post: bloom, tone mapping, grading]
    F5 --> G[hud / menu: list of quads -> renderer.draw_ui]
    G --> H[swap buffers]
```

- The client draws the past on purpose: by showing the world about 3 ticks behind the newest snapshot, it always has two snapshots to blend between.
- The HUD and the menus are pure layout code: they return a list of rectangles (plain, glyphs, icons, portraits) and the renderer draws them in one go.

## 7. Rendering

```mermaid
flowchart LR
    MD[MapData] --> VX[voxels: block mesh]
    MD --> PR[props: decor boxes + lights]
    MD --> WA[water: foam distances]
    TX[textures: block atlas] --> VX
    UV[UnitView list] --> AN[animator + hero_model: part matrices]
    VX --> SH[shadow map]
    PR --> SH
    AN --> SH
    SH --> SC[scene pass, HDR]
    VX --> SC
    PR --> SC
    WA --> SC
    AN --> SC
    SC --> DE[decals]
    DE --> PO[postfx: bloom, ACES, grading]
    PO --> UI[UI quads]
    UI --> OUT[window]
```

- The terrain, props and water are built **once per map**. Units and projectiles are refilled into one instance buffer **every frame** (every model is a set of boxes, drawn with one instanced cube).
- Lighting is shared by every shader: a warm sun with soft shadows, sky light, up to 32 point lights (lanterns, braziers, team crystals, orbs) and fog (into the sky abyss, or sea haze on water maps).
- Animations: `animation.UnitAnimator` turns a unit's state (dead, stunned, last action, walking) into a `Frame`, and `hero_model.pose_frame` turns that frame into a matrix for each part. The inspector uses the same code to play any clip on demand.

## 8. Tools and checks

| Command | What it is |
|---|---|
| `uv run moba-server [--map id] [--name text]` | The game server. |
| `uv run moba-client` | The game. |
| `uv run moba-inspect [subject]` | Model, animation, prop and map inspector. |
| `uv run moba-debug-client` | 2D top-down test client. |
| `uv run pytest` | Tests: simulation, combat, protocol, server in memory, client logic, rendering without a GPU, one GPU smoke test. |
| `uv run ruff check .` / `uv run pyright` | Lint (strict) and type checking (strict). |
