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
uv run moba-server      # start a server
uv run moba-client      # start a client

uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
uv run pyright          # type check (strict)
```
