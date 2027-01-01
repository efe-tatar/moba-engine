# Vibe-coded fun factory.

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

To try heroes out on training dummies (one ally, one enemy) and all four power-ups,
host the Training map: `uv run moba-server --map training`.

## Controls

| Input | Action |
|---|---|
| Right-click | Move, or attack an enemy |
| A, then left-click | Attack-move: walk there, fighting enemies on the way |
| Q W E R | Abilities, aimed at the cursor |
| Y | Lock the camera on your hero |
| Tab | Scoreboard |
| Esc | Menu |
| F11 | Full screen |

Keys go by their position on the keyboard, so on AZERTY the abilities are A Z E R and
attack-move is Q.

## Development

```sh
uv run pytest
uv run ruff check .
uv run pyright
```

To look at models, animations, props and maps up close:

```sh
uv run moba-inspect            # or: uv run moba-inspect hooker / shipyard / props
```

Drag with the left mouse button to orbit, the right one to pan, and scroll to zoom.
Left and Right change the subject, Up and Down the category, 1-6 the animation, and
Space pauses. The help at the bottom of the window lists the rest.

The design is described in [docs/design.md](docs/design.md), and how the code is
put together in [docs/architecture.md](docs/architecture.md). Statuses, triggers and
power-ups have their own page: [docs/statuses.md](docs/statuses.md).
