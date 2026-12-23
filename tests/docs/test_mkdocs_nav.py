"""The ``mkdocs.yml`` nav lists each page once, lists every ADR, and keeps the changelog at the top level.

Each redirect leads from a removed page to an existing one.
"""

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


def test_each_redirect_leads_from_a_removed_page_to_an_existing_one():
    redirects = next(
        plugin["redirects"]["redirect_maps"]
        for plugin in load_mkdocs_config()["plugins"]
        if isinstance(plugin, dict) and "redirects" in plugin
    )

    assert redirects
    assert [old for old in redirects if (DOCS / old).exists()] == []
    assert [new for new in redirects.values() if not (DOCS / new).is_file()] == []
