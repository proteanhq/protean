"""``docs/contents.md`` links every page under the guides, concepts, reference and patterns folders."""

import re

from tests.docs.support import DOCS

LISTED_FOLDERS = ("guides", "concepts", "reference", "patterns")
_LINK = re.compile(r"\]\(\./([^)#\s]+\.md)(?:#[^)]*)?\)")


def test_contents_links_every_page_in_the_listed_folders():
    linked = set(_LINK.findall((DOCS / "contents.md").read_text(encoding="utf-8")))
    pages = {
        page.relative_to(DOCS).as_posix()
        for folder in LISTED_FOLDERS
        for page in (DOCS / folder).rglob("*.md")
    }

    assert pages
    assert sorted(pages - linked) == []
