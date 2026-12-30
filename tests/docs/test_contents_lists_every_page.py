"""``docs/overview/contents.md`` links every page in the folders it covers.

The generated API pages, the quality report and the contents page itself are
left out.
"""

import posixpath
import re

from tests.docs.support import DOCS

LISTED_FOLDERS = (
    "overview",
    "tutorials",
    "guides",
    "concepts",
    "patterns",
    "reference",
)
CONTENTS = "overview/contents.md"
UNLISTED = {CONTENTS, "overview/quality.md"}
_LINK = re.compile(r"\]\((\.\.?/[^)#\s]+\.md)(?:#[^)]*)?\)")


def test_contents_links_every_page_in_the_listed_folders():
    linked = {
        posixpath.normpath(posixpath.join("overview", target))
        for target in _LINK.findall((DOCS / CONTENTS).read_text(encoding="utf-8"))
    }
    pages = {
        page.relative_to(DOCS).as_posix()
        for folder in LISTED_FOLDERS
        for page in (DOCS / folder).rglob("*.md")
        if not page.is_relative_to(DOCS / "reference/api")
    } - UNLISTED

    assert {page.split("/")[0] for page in pages} == set(LISTED_FOLDERS)
    assert sorted(pages - linked) == []
