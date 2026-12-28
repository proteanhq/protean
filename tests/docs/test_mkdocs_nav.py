"""The ``mkdocs.yml`` nav has seven tabs, each with its own folder of pages.

The nav lists each page once and lists every ADR. Each redirect leads from a
removed page to an existing one.
"""

from tests.docs.support import DOCS, load_mkdocs_config

# Tab label to the folder that holds its pages, in nav order.
TABS = {
    "Overview": "overview",
    "Tutorials": "tutorials",
    "How-to guides": "guides",
    "Concepts": "concepts",
    "Patterns": "patterns",
    "Reference": "reference",
    "Project": "project",
}


def _outside_the_tab_folder(tab: str, page: str) -> bool:
    if tab == "Overview" and page == "index.md":
        return False
    if tab == "Project" and (page == "changelog.md" or page.startswith("adr/")):
        return False
    return not page.startswith(f"{TABS[tab]}/")


def _nav_tabs() -> dict[str, list]:
    return {
        label: entries
        for tab in load_mkdocs_config()["nav"]
        for label, entries in tab.items()
    }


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


def test_the_nav_has_the_seven_tabs_in_order():
    labels = [
        next(iter(entry)) if isinstance(entry, dict) else entry
        for entry in load_mkdocs_config()["nav"]
    ]

    assert labels == list(TABS)


def test_each_tab_lists_only_pages_from_its_folder():
    pages = {tab: _nav_pages(entries) for tab, entries in _nav_tabs().items()}

    assert all(pages.values())
    assert [
        (tab, page)
        for tab, listed in pages.items()
        for page in listed
        if _outside_the_tab_folder(tab, page)
    ] == []


def test_the_project_tab_lists_the_changelog():
    assert {"Changelog": "changelog.md"} in _nav_tabs()["Project"]


def test_each_redirect_leads_from_a_removed_page_to_an_existing_one():
    redirects = next(
        plugin["redirects"]["redirect_maps"]
        for plugin in load_mkdocs_config()["plugins"]
        if isinstance(plugin, dict) and "redirects" in plugin
    )

    assert redirects
    assert [old for old in redirects if (DOCS / old).exists()] == []
    assert [new for new in redirects.values() if not (DOCS / new).is_file()] == []
