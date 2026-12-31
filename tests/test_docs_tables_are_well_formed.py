r"""Fail when a markdown table cell has a `|` inside a code span.

GitHub Flavored Markdown splits table rows on `|` before inline parsing, so a
pipe inside a code span still ends the cell. An escaped `\|` works on GitHub.
Python-markdown keeps the backslash inside a code span, and the docs site shows
it. No spelling of a pipe inside backticks is right in both. A raw
`<code>` tag with the HTML entity works:

    | `a` | <code>str &#124; None</code> |

GFM resolves entities after it splits rows, so the cell survives, and a browser
draws the entity as a pipe. A real `mkdocs build` showed no backslash and a
pipe in every converted span.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hooks.migration_guide import assemble

DOCS = Path(__file__).resolve().parents[1] / "docs"

pytestmark = pytest.mark.no_test_domain


def _offending_rows(text: str) -> list[tuple[int, str]]:
    """Return the line number and text of each code span in a table row that holds a pipe, escaped or not."""
    bad: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        # A literal pipe inside `<code>` breaks the row as it does inside backticks.
        # GitHub's renderer splits a three-column row with `<code>int | None</code>`
        # into two cells and drops the third with no warning. The match is
        # non-greedy, so two code tags in one row never read as one span.
        spans = re.findall(r"`([^`]+)`", line) + re.findall(r"<code>(.*?)</code>", line)
        bad.extend((number, span) for span in spans if "|" in span)
    return bad


class TestTableCellsCarryNoPipes:
    def test_the_docs_tree_is_there(self):
        assert DOCS.is_dir(), f"{DOCS} is missing"
        assert list(DOCS.rglob("*.md")), "no markdown found under docs/"

    def test_no_table_cell_has_a_pipe_in_a_code_span(self):
        offenders = []
        for page in sorted(DOCS.rglob("*.md")):
            for number, span in _offending_rows(assemble(page)):
                offenders.append(f"{page.relative_to(DOCS)}:{number} -> `{span}`")

        assert not offenders, (
            "A `|` inside a backtick span in a table cell ends the cell on "
            "GitHub; escaping it as `\\|` publishes the backslash on the docs "
            "site. Use a raw code tag with the entity instead, which is correct "
            "in both:\n"
            "    <code>str &#124; None</code>\n  " + "\n  ".join(offenders)
        )

    def test_the_check_recognises_every_broken_form(self):
        assert _offending_rows("| `a` | `int | None` | bare backticks |")
        assert _offending_rows(r"| `a` | `int \| None` | escaped backticks |")
        assert _offending_rows("| `a` | <code>int | None</code> | bare tag |")

        assert _offending_rows("| `a` | <code>int &#124; None</code> | ok |") == []

    def test_two_code_tags_in_one_row_are_not_read_as_one_span(self):
        # The Q-operator table has rows like this, and a greedy match would span both tags.
        row = "| <code>&#124;</code> | OR | <code>Q(a) &#124; Q(b)</code> |"
        assert _offending_rows(row) == []
