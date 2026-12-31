"""The ``mkdocs.yml`` nav, redirects and ``llms.txt`` sections match the pages.

Each tab lists pages from its own folder. The Overview tab also lists the home
page, and the Project tab also lists the changelog and the ADRs.
"""

from fnmatch import fnmatch

import pytest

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

# Old folder to new folder, for each folder of pages that moved as a whole.
MOVED_FOLDERS = {
    "api/": "reference/api/",
    "community/contributing/": "project/contributing/",
    "concepts/protean-check/rules/": "reference/check-rules/",
    "guides/getting-started/es-tutorial/": "tutorials/fidelis/",
    "guides/getting-started/tutorial/": "tutorials/bookshelf/",
    "reference/migration/": "guides/migration/",
}


def _plugin_config(name: str) -> dict:
    return next(
        plugin[name]
        for plugin in load_mkdocs_config()["plugins"]
        if isinstance(plugin, dict) and name in plugin
    )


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


def test_the_nav_has_the_tabs_in_order():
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
    redirects = _plugin_config("redirects")["redirect_maps"]

    assert redirects
    assert [old for old in redirects if (DOCS / old).exists()] == []
    assert [new for new in redirects.values() if not (DOCS / new).is_file()] == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("api/aggregate.md", "reference/api/aggregate.md"),
        ("community/contributing/setup.md", "project/contributing/setup.md"),
        ("community/index.md", "project/index.md"),
        ("community/quality.md", "overview/quality.md"),
        ("concepts/comparisons.md", "overview/comparisons.md"),
        (
            "concepts/internals/ir-specification.md",
            "reference/ir-specification.md",
        ),
        (
            "concepts/protean-check/rules/unindexed-filter-path.md",
            "reference/check-rules/unindexed-filter-path.md",
        ),
        ("api/fields/embedded.md", "reference/api/fields/index.md"),
        ("contents.md", "overview/contents.md"),
        ("glossary.md", "reference/glossary.md"),
        (
            "guides/getting-started/es-tutorial/index.md",
            "tutorials/fidelis/index.md",
        ),
        ("guides/getting-started/hello.md", "tutorials/hello.md"),
        ("guides/getting-started/installation.md", "tutorials/installation.md"),
        ("guides/getting-started/quickstart.md", "tutorials/quickstart.md"),
        ("guides/getting-started/tutorial/index.md", "tutorials/bookshelf/index.md"),
        ("how-do-i.md", "guides/how-do-i.md"),
        ("reference/api/fields/embedded.md", "reference/api/fields/index.md"),
        (
            "tutorials/bookshelf/16-message-tracing.md",
            "guides/observability/correlation-and-causation.md",
        ),
        (
            "tutorials/bookshelf/17-dead-letter-queues.md",
            "guides/server/dead-letter-queues.md",
        ),
        ("tutorials/bookshelf/18-monitoring.md", "guides/server/monitoring.md"),
        (
            "tutorials/bookshelf/19-priority-lanes.md",
            "guides/server/using-priority-lanes.md",
        ),
        (
            "tutorials/bookshelf/20-process-managers.md",
            "tutorials/bookshelf/16-process-managers.md",
        ),
        (
            "tutorials/bookshelf/21-query-patterns.md",
            "tutorials/bookshelf/17-query-patterns.md",
        ),
        (
            "tutorials/bookshelf/22-full-picture.md",
            "tutorials/bookshelf/18-full-picture.md",
        ),
        (
            "tutorials/fidelis/16-message-tracing.md",
            "guides/observability/correlation-and-causation.md",
        ),
        (
            "tutorials/fidelis/17-dead-letter-queues.md",
            "guides/server/dead-letter-queues.md",
        ),
        ("tutorials/fidelis/18-monitoring-health.md", "guides/server/monitoring.md"),
        (
            "tutorials/fidelis/19-priority-lanes.md",
            "guides/server/using-priority-lanes.md",
        ),
        (
            "tutorials/fidelis/20-rebuilding-projections.md",
            "tutorials/fidelis/16-rebuilding-projections.md",
        ),
        (
            "tutorials/fidelis/21-event-store-database.md",
            "tutorials/fidelis/17-event-store-database.md",
        ),
        (
            "tutorials/fidelis/22-the-full-picture.md",
            "tutorials/fidelis/18-the-full-picture.md",
        ),
        ("reference/applicability.md", "overview/applicability.md"),
        ("reference/migration/v0-19.md", "guides/migration/v0-19.md"),
        ("reference/security.md", "overview/security.md"),
        ("reference/troubleshooting.md", "guides/troubleshooting.md"),
        ("why-protean.md", "overview/why-protean.md"),
    ],
)
def test_a_moved_page_redirects_to_its_new_path(old, new):
    assert _plugin_config("redirects")["redirect_maps"].get(old) == new


def test_no_redirect_leads_to_another_redirect():
    redirects = _plugin_config("redirects")["redirect_maps"]

    assert redirects
    assert [old for old, new in redirects.items() if new in redirects] == []


@pytest.mark.parametrize(("old_folder", "new_folder"), MOVED_FOLDERS.items())
def test_a_moved_folder_redirects_each_page_to_its_final_path(old_folder, new_folder):
    """A page the new folder no longer has shares the redirect of its path there."""
    redirects = _plugin_config("redirects")["redirect_maps"]
    moved = {old: new for old, new in redirects.items() if old.startswith(old_folder)}

    assert moved
    paths_after_the_move = {
        old: new_folder + old.removeprefix(old_folder) for old in moved
    }
    assert moved == {
        old: redirects.get(path, path) for old, path in paths_after_the_move.items()
    }


@pytest.mark.parametrize(
    "old_folder",
    [
        "guides/getting-started/es-tutorial/",
        "guides/getting-started/tutorial/",
    ],
)
def test_every_chapter_of_a_moved_tutorial_has_a_redirect(old_folder):
    """Each tutorial had chapters 1 to 22 and an index when its folder moved."""
    redirects = _plugin_config("redirects")["redirect_maps"]
    pages = [
        old.removeprefix(old_folder) for old in redirects if old.startswith(old_folder)
    ]

    assert "index.md" in pages
    assert sorted(int(page[:2]) for page in pages if page != "index.md") == list(
        range(1, 23)
    )


def test_llms_txt_lists_each_nav_page_under_its_tab():
    sections = _plugin_config("llmstxt")["sections"]

    assert list(sections) == list(TABS)
    assert [
        (tab, page)
        for tab, entries in _nav_tabs().items()
        for page in _nav_pages(entries)
        if not any(fnmatch(page, pattern) for pattern in sections[tab])
    ] == []
