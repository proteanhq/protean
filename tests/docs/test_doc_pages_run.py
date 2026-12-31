"""All pages run once, in one child interpreter.

Each page is its own test case, so a failure names the page. The runner in
``tests/support/snippets.py`` runs the blocks of one page top to bottom. Each
block that builds a ``Domain`` starts a new namespace, and the runner
initializes and closes the domains of the earlier blocks before it runs. After
the last block, it initializes the page's remaining domains. Before a block
runs, the runner replaces a ``--8<-- "<spec>"`` line with the code it includes
from ``docs_src`` or ``examples``. A later inline block can then use the
elements of an include.

A block whose first line is ``# fragment`` does not run. The marker suits these
blocks:

- a signature, or part of a class or a method
- a wrong example shown on purpose
- code that needs a service ``protean test`` does not start
- code that starts a server or otherwise blocks

A page whose blocks fail goes on ``ALLOWLIST``. Marking a block ``# fragment``
to hide an error is not allowed, with one exception. A block that holds only
``--8<--`` include lines may carry the marker when a test in ``tests/docs``
runs each included ``docs_src`` file whole. Such a block declares a class
after its domain's ``init()``, or uses a name that a block of an earlier
domain or a fragment binds.

The allowlist is strict. A listed page may fail. A listed page fails when all
its blocks pass. The test also fails on an entry for a page that is gone or has
no Python blocks.

Two checks have no allowlist: every block that is not a fragment must parse,
and every include must resolve. A ``python`` block that starts with ``>>>`` is
a REPL transcript and must use a ``pycon`` fence.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.docs.support import DOCS, REPO_ROOT, load_mkdocs_config
from tests.support.snippets import (
    evaluate_one,
    extract_blocks,
    include_expander,
    parse_problems,
    run_snippets,
)

pytestmark = pytest.mark.no_test_domain

# The folders an include path is relative to, searched in order. They must
# match ``pymdownx.snippets.base_path`` in mkdocs.yml.
SNIPPET_BASES = (REPO_ROOT / "docs_src", REPO_ROOT / "examples")

# Folders the child interpreter imports from, ahead of everything else. A
# tutorial page imports the ``bookshelf`` package its chapters build.
PYTHONPATH = (REPO_ROOT / "docs_src" / "guides" / "getting-started" / "tutorial",)

# The guides of the released versions. Each keeps the code of its release, and a
# later release can refuse that code.
RELEASED_MIGRATION_PAGES = (
    "guides/migration/v0-15.md",
    "guides/migration/v0-16.md",
    "guides/migration/v0-17.md",
    "guides/migration/v0-18.md",
)

# Folders and pages under docs/ that are not run: the decision records keep their
# code as it was when the decision was made, and the API pages are generated.
EXCLUDED = ("adr", "reference/api", *RELEASED_MIGRATION_PAGES)

expand = include_expander(SNIPPET_BASES)


def in_scope(path: Path) -> bool:
    page = path.relative_to(DOCS)
    return not any(page.is_relative_to(excluded) for excluded in EXCLUDED)


def discover_pages(docs: Path = DOCS) -> list[Path]:
    return sorted(
        path
        for path in docs.rglob("*.md")
        if in_scope(path) and extract_blocks(path.read_text(encoding="utf-8"))
    )


PAGES = discover_pages()
LABELS = [path.relative_to(DOCS).as_posix() for path in PAGES]

# Pages with a block that fails today, relative to docs/. Fix the page, then
# delete its entry.
ALLOWLIST: frozenset[str] = frozenset({})


@pytest.fixture(scope="module")
def page_results(tmp_path_factory: pytest.TempPathFactory) -> dict[str, dict]:
    results = run_snippets(
        DOCS,
        PAGES,
        tmp_path_factory.mktemp("doc-pages"),
        expand=expand,
        pythonpath=PYTHONPATH,
    )
    assert [r["file"] for r in results] == LABELS
    return {r["file"]: r for r in results}


@pytest.mark.parametrize("page", LABELS)
def test_page_runs_or_is_allowlisted(page: str, page_results: dict[str, dict]):
    problems = evaluate_one(page_results[page], ALLOWLIST)
    assert problems == [], "\n".join(problems)


def test_every_allowlisted_page_exists_and_has_python_blocks():
    stale = sorted(ALLOWLIST - set(LABELS))
    assert stale == [], (
        "on the allowlist but not a page with python blocks; remove the entry: "
        + ", ".join(stale)
    )


def test_every_block_parses_and_every_include_resolves():
    problems = [
        problem
        for path, label in zip(PAGES, LABELS, strict=True)
        for problem in parse_problems(path, label, expand)
    ]
    assert problems == [], "\n".join(problems)


# Wider than the extractor's fence pattern on purpose: any case, ``python3``
# and ``{.python}``. A docs page using one of those forms breaks the count.
_ANY_PY_FENCE = re.compile(
    r"^\s*(`{3,}|~{3,})\s*(python3?|py3?|\{\s*\.py(thon)?\b[^}]*\})(\s.*)?$",
    re.IGNORECASE,
)
_ANY_FENCE_OPEN = re.compile(r"^\s*(`{3,}|~{3,})")
# Quoted values and ``{...}`` lists, where a backtick fence may hold a backtick.
# A ``{...}`` list runs to the last ``}``, as superfences reads it.
_QUOTED_INFO = re.compile(r"\"[^\"]*\"|'[^']*'|\{.*\}")


def count_python_fences(text: str) -> int:
    """Count the lines in ``text`` that open a Python fence outside any fence.

    Every fence, Python ones included, is tracked through its closing fence,
    so a Python opener written inside another fence is not counted.
    A backtick line with a backtick outside a quoted value or a ``{...}``
    list opens no fence.
    """
    count = 0
    close = None
    for line in text.splitlines():
        if close:
            if close.match(line):
                close = None
            continue
        opener = _ANY_FENCE_OPEN.match(line)
        if opener and not (
            opener.group(1)[0] == "`"
            and "`" in _QUOTED_INFO.sub("", line[opener.end() :])
        ):
            count += bool(_ANY_PY_FENCE.match(line))
            fence = opener.group(1)
            close = re.compile(rf"^\s*{re.escape(fence[0])}{{{len(fence)},}}\s*$")
    return count


def test_page_discovery_is_not_vacuous():
    blocks = sum(len(extract_blocks(p.read_text(encoding="utf-8"))) for p in PAGES)
    # Count every Python fence opener outside another fence, in any form, so
    # a variant the extractor skips breaks the count.
    independent = sum(
        count_python_fences(path.read_text(encoding="utf-8"))
        for path in DOCS.rglob("*.md")
        if in_scope(path)
    )
    assert blocks == independent
    assert len(PAGES) >= 200
    assert blocks >= 1400


def test_only_the_released_migration_pages_are_left_out():
    folder = DOCS / "guides" / "migration"
    pages = {
        path.relative_to(DOCS).as_posix()
        for path in folder.glob("*.md")
        if extract_blocks(path.read_text(encoding="utf-8"))
    }
    assert "guides/migration/v0-19.md" in LABELS
    assert pages - set(LABELS) == {
        "guides/migration/v0-15.md",
        "guides/migration/v0-17.md",
        "guides/migration/v0-18.md",
    }
    assert all((DOCS / page).is_file() for page in RELEASED_MIGRATION_PAGES)


_NESTED_PYTHON_FENCE = (
    "````markdown\n"
    "```python\n"
    'raise ValueError("shown")\n'
    "```\n"
    "````\n"
    "\n"
    "```python\n"
    "x = 1\n"
    "```\n"
)


def test_the_count_skips_a_python_fence_inside_a_longer_fence():
    assert count_python_fences(_NESTED_PYTHON_FENCE) == 1


def test_the_count_includes_a_python_fence_with_a_backtick_in_its_title():
    assert count_python_fences('```python title="a`b"\nx = 1\n```\n') == 1


def test_the_count_skips_a_backtick_line_with_a_backtick_in_its_info():
    assert count_python_fences("``` a ` b\n```python\nx = 1\n```\n") == 1


def test_the_count_includes_a_python_fence_with_a_quoted_brace_in_its_attributes():
    assert count_python_fences('```python {title="}a`b"}\nx = 1\n```\n') == 1


def test_the_count_skips_a_python_fence_inside_a_fence_with_a_quoted_brace():
    text = '```text {title="}a`b"}\n```python\nx = 1\n```\n'
    assert count_python_fences(text) == 0


def test_snippet_bases_match_mkdocs():
    config = load_mkdocs_config()
    options = next(
        entry["pymdownx.snippets"]
        for entry in config["markdown_extensions"]
        if isinstance(entry, dict) and "pymdownx.snippets" in entry
    )
    assert [REPO_ROOT / base for base in options["base_path"]] == list(SNIPPET_BASES)
