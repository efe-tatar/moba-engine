# MOBA

A small server-authoritative MOBA, written in Python without a game engine.
See [docs/design.md](docs/design.md).

## Layout

- `shared/` – simulation, map, protocol (no rendering code)
- `server/` – headless dedicated server
- `client/` – window, input, renderer, UI
- `data/` – heroes, abilities, items, maps, modes (TOML)
- `tests/`

## Usage

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync                 # install everything
uv run moba-server      # start a server (map: sky_bridge; --map test_arena for the old one)
uv run moba-client --name Efe --hero yusuf   # 3D client (heroes: yusuf, hooker)
uv run moba-debug-client --name Efe      # 2D debug client (right-click: move/attack, S: stop)
uv run moba-debug-client --host 192.168.1.20   # join a server on another machine

uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run pyright          # type check (strict)
```

## 3D client controls

Keys are bound by **position**, so they work the same on any layout. The labels below
are for QWERTY; on AZERTY, Q is A, W is Z and Y stays Y.

| Input | Action |
|---|---|
| Right-click on the ground (hold to keep steering) | Move |
| Right-click on an enemy | Attack it |
| Q W E R | Cast abilities towards the cursor (A Z E R on AZERTY) |
| S | Stop |
| Y | Lock / unlock the camera on your hero |
| Tab (hold) | Scoreboard |
| Mouse over an ability | Its tooltip |
| Space (hold) | Centre the camera on your hero |
| Arrow keys, or mouse at a screen edge | Move the camera |
| Mouse wheel | Zoom |
| F11 | Full screen / window (the client starts full screen; `--windowed` to start in a window) |
| Esc | Quit |
