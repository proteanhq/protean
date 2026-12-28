"""Check that the `protean.testing` reference page lists everything the module exports.

The page uses an mkdocstrings `members:` allowlist, which sets the order and the
grouping. The allowlist is a second list beside `__all__`. A name missing from
the allowlist renders nowhere. `tests/test_stable_surface.py` runs the same kind of
check on the stable-surface page.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import protean.testing

# The tests read only a markdown file and static metadata, so they skip the domain fixture.
pytestmark = pytest.mark.no_test_domain

PAGE = Path(__file__).resolve().parents[1] / "docs" / "reference" / "api" / "testing.md"


def _documented_members() -> list[str]:
    """Return every name listed under a `members:` block on the page."""
    assert PAGE.is_file(), f"{PAGE} is missing"
    members: list[str] = []
    in_block = False
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        if re.fullmatch(r"\s*members:\s*", line):
            in_block = True
            continue
        if in_block:
            entry = re.fullmatch(r"\s*-\s*(\w+)\s*", line)
            if entry:
                members.append(entry.group(1))
            else:
                in_block = False
    return members


class TestTheTestingPageMatchesTheModule:
    def test_the_page_exists_and_lists_members(self):
        assert PAGE.exists(), f"{PAGE} is missing"
        assert _documented_members(), (
            "no `members:` entries parsed from the page; the parser or the "
            "page format changed"
        )

    def test_every_exported_name_is_documented(self):
        documented = set(_documented_members())
        missing = sorted(set(protean.testing.__all__) - documented)
        assert not missing, (
            "`protean.testing` exports these, but docs/reference/api/testing.md does not "
            f"list them, so they render nowhere: {missing}. Add each to a "
            "`members:` block on the page."
        )

    def test_the_page_documents_nothing_that_is_not_exported(self):
        # A stale entry makes mkdocstrings fail the strict build.
        extra = sorted(set(_documented_members()) - set(protean.testing.__all__))
        assert not extra, (
            "docs/reference/api/testing.md lists names `protean.testing` does not export: "
            f"{extra}"
        )
