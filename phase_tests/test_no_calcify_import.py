"""Nothing under phase_tests/ imports calcify: the phase tests drive it from outside."""

import ast
from pathlib import Path

import pytest


def _calcify_imports(path: Path) -> list[str]:
    """The calcify modules that the Python file at `path` imports."""
    imported: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        match node:
            case ast.Import(names=names):
                imported += [alias.name for alias in names]
            case ast.ImportFrom(module=str(module), level=0):
                imported.append(module)
            case _:
                pass
    return [module for module in imported if module.split('.')[0] == 'calcify']


def test_no_phase_test_file_imports_calcify():
    files = sorted(Path(__file__).parent.rglob('*.py'))
    assert Path(__file__) in files

    assert {str(path): found for path in files if (found := _calcify_imports(path))} == {}


@pytest.mark.parametrize(
    ('source', 'found'),
    [
        ('import calcify', ['calcify']),
        ('import os, calcify.model as model', ['calcify.model']),
        ('from calcify import main', ['calcify']),
        ('def later():\n    from calcify.api import Context', ['calcify.api']),
        ('import calcify_client\nfrom phase_tests.calcify_server import running_calcify\n"import calcify"', []),
    ],
)
def test_the_scan_finds_imports_of_calcify(tmp_path: Path, source: str, found: list[str]):
    path = tmp_path / 'module.py'
    _ = path.write_text(source)

    assert _calcify_imports(path) == found
