"""Strict reading of TOML tables, with errors that say where the problem is.

Unknown keys are errors too: a typo like `cooldwn = 5` must not be silently ignored.
"""

import math
from typing import Any


class DataError(ValueError):
    pass


class Table:
    def __init__(self, raw: dict[str, Any], where: str) -> None:
        self.raw = raw
        self.where = where
        self._used: set[str] = set()

    def has(self, key: str) -> bool:
        return key in self.raw

    def _get(self, key: str) -> object:
        self._used.add(key)
        return self.raw.get(key)

    def error(self, message: str) -> DataError:
        return DataError(f"{self.where}: {message}")

    def number(self, key: str, default: float | None = None, minimum: float = -math.inf) -> float:
        value = self._get(key)
        if value is None:
            if default is None:
                raise self.error(f"missing number {key!r}")
            return default
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise self.error(f"{key!r} must be a number")
        if not math.isfinite(value) or value < minimum:
            raise self.error(f"{key!r} must be at least {minimum}")
        return float(value)

    def string(self, key: str, default: str | None = None, choices: tuple[str, ...] = ()) -> str:
        value = self._get(key)
        if value is None:
            if default is None:
                raise self.error(f"missing text {key!r}")
            return default
        if not isinstance(value, str):
            raise self.error(f"{key!r} must be text")
        if choices and value not in choices:
            raise self.error(f"{key!r} must be one of {', '.join(choices)} (got {value!r})")
        return value

    def boolean(self, key: str, default: bool) -> bool:
        value = self._get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            raise self.error(f"{key!r} must be true or false")
        return value

    def strings(self, key: str) -> list[str]:
        value = self._get(key)
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):  # pyright: ignore[reportUnknownVariableType]
            raise self.error(f"{key!r} must be a list of text")
        return list(value)  # pyright: ignore[reportUnknownArgumentType]

    def table(self, key: str) -> "Table | None":
        value = self._get(key)
        if value is None:
            return None
        if not isinstance(value, dict):
            raise self.error(f"{key!r} must be a table")
        return Table(value, f"{self.where}.{key}")  # pyright: ignore[reportUnknownArgumentType]

    def tables(self, key: str) -> "list[Table]":
        value = self._get(key)
        if value is None:
            return []
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):  # pyright: ignore[reportUnknownVariableType]
            raise self.error(f"{key!r} must be a list of tables ([[{key}]])")
        return [Table(v, f"{self.where}.{key}[{i}]") for i, v in enumerate(value)]  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]

    def numbers_table(self, key: str) -> dict[str, float]:
        """A table of name -> number, like `cost = { mana = 50 }`."""
        sub = self.table(key)
        if sub is None:
            return {}
        return {name: sub.number(name, minimum=0) for name in list(sub.raw)}

    def done(self) -> None:
        """Raise if the table has keys nobody read (typos, unsupported options)."""
        unknown = sorted(set(self.raw) - self._used)
        if unknown:
            raise self.error(f"unknown key(s): {', '.join(unknown)}")
