"""The server must stay runnable on a headless machine: no rendering libraries."""

import subprocess
import sys


def test_server_does_not_import_rendering_libraries() -> None:
    code = (
        "import sys, moba_server.main, moba_shared.constants;"
        "bad = {'glfw', 'moderngl', 'glm', 'pyglm', 'tkinter'} & set(sys.modules);"
        "sys.exit(f'server imported {bad}' if bad else 0)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr + result.stdout
