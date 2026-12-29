"""What the menu remembers between runs: name, hero, last server address.

Stored as JSON in the user's config folder. A missing or broken file means defaults.
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

MAX_NAME_LENGTH = 16
MAX_ADDRESS_LENGTH = 64


@dataclass(slots=True)
class Settings:
    name: str = ""
    hero: str = ""
    address: str = "127.0.0.1"


def settings_path() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "moba" / "client.json"


def load_settings(path: Path) -> Settings:
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(raw, dict):
        return Settings()
    values: dict[str, object] = raw  # pyright: ignore[reportUnknownVariableType]
    settings = Settings()
    for key, limit in (("name", MAX_NAME_LENGTH), ("hero", 64), ("address", MAX_ADDRESS_LENGTH)):
        value = values.get(key)
        if isinstance(value, str):
            setattr(settings, key, value[:limit])
    return settings


def save_settings(path: Path, settings: Settings) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    except OSError:
        pass  # not being able to remember is no reason to stop playing


def parse_address(text: str, default_port: int) -> tuple[str, int] | None:
    """'host' or 'host:port' -> (host, port); None if it makes no sense."""
    text = text.strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    host, sep, port_text = text.rpartition(":")
    if not sep:
        return text, default_port
    if not host or not port_text.isdigit() or not 0 < int(port_text) < 65536:
        return None
    return host, int(port_text)
