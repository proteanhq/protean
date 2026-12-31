"""The docs name no removed command, removed page or open FIXME."""

import pytest

from hooks.migration_guide import assemble
from tests.docs.support import DOCS, REPO_ROOT

_SOURCES = [
    *sorted(DOCS.rglob("*.md")),
    REPO_ROOT / "mkdocs.yml",
    REPO_ROOT / "README.md",
]


@pytest.mark.parametrize(
    "stale",
    [
        # The command is `protean db`.
        "protean database",
        # The page was folded into coordinating-long-running-processes.md.
        "process-manager-lifecycle",
        # The page was merged into the home page.
        "start-here",
        "FIXME",
    ],
)
def test_no_source_names(stale: str):
    hits = [
        f"{path.relative_to(REPO_ROOT)}:{number}"
        for path in _SOURCES
        for number, line in enumerate(assemble(path).splitlines(), 1)
        if stale in line
    ]

    assert hits == []
