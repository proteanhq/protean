"""The chapters of both tutorials are numbered in order, and the last links the guides."""

import re

import pytest

from tests.docs.support import DOCS, load_mkdocs_config

pytestmark = pytest.mark.no_test_domain

OPERATIONS_GUIDES = (
    "guides/observability/correlation-and-causation.md",
    "guides/server/dead-letter-queues.md",
    "guides/server/monitoring.md",
    "guides/server/using-priority-lanes.md",
)


def _nav_labels(entries: list) -> dict[str, str]:
    """Map the path of each labelled page in the nav to its label."""
    labels: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for label, value in entry.items():
            if isinstance(value, list):
                labels.update(_nav_labels(value))
            else:
                labels[value] = label
    return labels


@pytest.mark.parametrize("tutorial", ["bookshelf", "fidelis"])
def test_file_names_headings_and_nav_labels_number_the_chapters_in_order(tutorial):
    pages = sorted((DOCS / "tutorials" / tutorial).glob("[0-9]*.md"))
    nav = [
        (path, label)
        for path, label in _nav_labels(load_mkdocs_config()["nav"]).items()
        if path.startswith(f"tutorials/{tutorial}/")
    ]
    headings = [page.read_text(encoding="utf-8").splitlines()[0] for page in pages]

    assert pages
    numbers = list(range(1, len(pages) + 1))
    assert [int(page.name[:2]) for page in pages] == numbers
    assert [path for path, _ in nav] == [
        page.relative_to(DOCS).as_posix() for page in pages
    ]
    assert [label.split(". ")[0] for _, label in nav] == [str(n) for n in numbers]
    assert [heading.split(":")[0] for heading in headings] == [
        f"# Chapter {n}" for n in numbers
    ]


@pytest.mark.parametrize(
    "page", ["bookshelf/18-full-picture.md", "fidelis/18-the-full-picture.md"]
)
def test_the_closing_chapter_links_each_operations_guide(page):
    text = (DOCS / "tutorials" / page).read_text(encoding="utf-8")
    section = re.split(
        r"^### ", text.split("### Operating the system\n")[1], flags=re.MULTILINE
    )

    assert re.findall(r"\]\(\.\./\.\./([^)#]+)", section[0]) == list(OPERATIONS_GUIDES)
