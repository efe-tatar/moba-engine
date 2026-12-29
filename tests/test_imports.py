"""Every module must at least import (catches errors in code no other test runs)."""

import importlib
import pkgutil

import pytest

import moba_client
import moba_server
import moba_shared

MODULES = [
    info.name
    for package in (moba_shared, moba_server, moba_client)
    for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}.")
]


@pytest.mark.parametrize("name", MODULES)
def test_module_imports(name: str) -> None:
    importlib.import_module(name)
