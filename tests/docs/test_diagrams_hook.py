"""The docs build swaps each Mermaid diagram for its rendered SVGs."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.no_test_domain


def _load(path: str) -> ModuleType:
    file = REPO / path
    spec = importlib.util.spec_from_file_location(f"{file.parent.name}_diagrams", file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def hook() -> ModuleType:
    return _load("hooks/diagrams.py")


@pytest.fixture
def page() -> SimpleNamespace:
    return SimpleNamespace(file=SimpleNamespace(src_uri="a/b.md", url="a/b/"))


def test_every_diagram_has_both_rendered_files() -> None:
    tool = _load("tools/diagrams.py")
    missing = [
        f"{key}-{theme}.svg"
        for key in tool.sources()
        for theme in ("light", "dark")
        if not (tool.OUT / f"{key}-{theme}.svg").exists()
    ]

    assert missing == [], "Run: python3 tools/diagrams.py"


def test_an_included_diagram_becomes_its_svgs(
    hook: ModuleType, page: SimpleNamespace
) -> None:
    line = '--8<-- "diagrams/schema-evolution-ladder.md"'

    result = hook.on_page_markdown(f"Before\n\n{line}\n\nAfter\n", page, None, None)

    assert "```mermaid" not in result
    assert line not in result
    assert result.count("assets/diagrams/") == 2
    assert result.startswith("Before\n\n<p") and result.endswith("</p>\n\nAfter\n")


def test_a_page_left_with_a_mermaid_block_is_reported(
    hook: ModuleType, page: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    hook.on_page_content('<pre class="mermaid"><code>x</code></pre>', page, None, None)

    with caplog.at_level(logging.WARNING, logger="mkdocs.hooks.diagrams"):
        # `mkdocs` loggers may not propagate once a build has configured them.
        hook.LOG.addHandler(caplog.handler)
        try:
            hook.on_post_build({})
        finally:
            hook.LOG.removeHandler(caplog.handler)

    assert "a/b.md" in caplog.text


def test_a_page_without_a_mermaid_block_is_not_reported(
    hook: ModuleType, page: SimpleNamespace
) -> None:
    hook.on_page_content("<p>text</p>", page, None, None)

    assert hook.missing == set()
