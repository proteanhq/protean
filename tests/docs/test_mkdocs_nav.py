"""The ``mkdocs.yml`` nav lists each page once, lists every ADR, and keeps the changelog at the top level."""

from tests.docs.support import DOCS, load_mkdocs_config


def _nav_pages(entries: list) -> list[str]:
    pages: list[str] = []
    for entry in entries:
        value = next(iter(entry.values())) if isinstance(entry, dict) else entry
        if isinstance(value, list):
            pages.extend(_nav_pages(value))
        else:
            pages.append(value)
    return pages


def test_the_nav_lists_each_page_once():
    pages = _nav_pages(load_mkdocs_config()["nav"])

    assert pages
    assert sorted({page for page in pages if pages.count(page) > 1}) == []


def test_the_nav_lists_every_adr():
    pages = set(_nav_pages(load_mkdocs_config()["nav"]))
    adrs = {
        path.relative_to(DOCS).as_posix() for path in (DOCS / "adr").glob("[0-9]*.md")
    }

    assert adrs
    assert sorted(adrs - pages) == []


def test_the_changelog_is_a_top_level_nav_entry():
    assert {"Changelog": "changelog.md"} in load_mkdocs_config()["nav"]
