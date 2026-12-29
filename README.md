# Vibe-codded fun factory.

A small multiplayer arena game to play with friends on a local network.

![A fight on the Sky Bridge](docs/screenshots/fight.png)

![The start menu](docs/screenshots/menu.png)

## Play

You need [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run moba-server --name "My room"   # one player hosts
uv run moba-client                    # everyone, the host too
```

In the client, type your name, pick a hero and double-click the server in the list.
If it isn't listed, type its address and press Join. The host's firewall must allow
UDP port 27015.

## Controls

| Input | Action |
|---|---|
| Right-click | Move, or attack an enemy |
| Q W E R | Abilities, aimed at the cursor |
| Y | Lock the camera on your hero |
| Tab | Scoreboard |
| Esc | Menu |
| F11 | Full screen |

Keys go by their position on the keyboard, so on AZERTY the abilities are A Z E R.

## Development

```sh
uv run pytest
uv run ruff check .
uv run pyright
```

The design is described in [docs/design.md](docs/design.md).
