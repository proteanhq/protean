"""No live file of the repo imports a name that ``protean.fields`` no longer exports."""

import ast
import re
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.field.test_removed_names import REMOVED

pytestmark = pytest.mark.no_test_domain

_ROOT = Path(__file__).resolve().parents[2]
_MODULES = {
    "protean.fields",
    "protean.fields.association",
    "protean.fields.base",
    "protean.fields.basic",
    "protean.fields.containers",
    "protean.fields.simple",
}
# Old source that ``protean upgrade`` reads, and pages that show the old forms.
_OLD_FORMS = (
    "docs/adr/",
    "docs/guides/migration/",
    "docs/reference/cli/upgrade.md",
    "docs_src/reference/migration/",
    "tests/ext/fixtures/removed_field_import.py",
    "tests/support/upgrade_trees/",
    "tests/upgrade/source_trees/",
)


def _python_sources() -> Iterator[tuple[str, str]]:
    """Yield the path and the text of each Python file and each Python block in the docs."""
    for root in ("src", "tests", "docs_src"):
        for path in (_ROOT / root).rglob("*.py"):
            yield path.relative_to(_ROOT).as_posix(), path.read_text(encoding="utf-8")
    for path in (_ROOT / "docs").rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        for block in re.findall(r"```python[^\n]*\n(.*?)```", text, re.DOTALL):
            yield path.relative_to(_ROOT).as_posix(), textwrap.dedent(block)


def _removed_imports(text: str) -> list[str]:
    """Return the removed names that ``text`` imports or reads through a module path."""
    if "protean.fields" not in text:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _MODULES:
            names += [alias.name for alias in node.names]
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in REMOVED
            and ast.unparse(node.value) in _MODULES
        ):
            names.append(node.attr)
    return [name for name in names if name in REMOVED]


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("from protean.fields import String, field\n", ["String"]),
        ("from protean.fields.base import Field\n", ["Field"]),
        ("import protean.fields\n\nx = protean.fields.HasMany\n", ["HasMany"]),
        ("from pydantic import Field\n", []),
    ],
)
def test_the_scan_finds_a_removed_name(text, names):
    assert _removed_imports(text) == names


def test_no_live_file_imports_a_removed_name():
    found = {
        path: names
        for path, text in _python_sources()
        if (names := _removed_imports(text))
    }

    # The old-form trees import removed names, so an empty result means a broken scan.
    assert "tests/ext/fixtures/removed_field_import.py" in found
    assert {
        path: names for path, names in found.items() if not path.startswith(_OLD_FORMS)
    } == {}
