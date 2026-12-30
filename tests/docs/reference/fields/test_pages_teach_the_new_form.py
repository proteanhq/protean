"""The field pages teach one way to declare a field."""

import re

import pytest

from tests.docs.support import DOCS
from tests.support.anchors import headings

FIELD_PAGES = sorted(
    [
        *(DOCS / "reference" / "fields").rglob("*.md"),
        *(DOCS / "guides" / "domain-definition").rglob("*.md"),
    ]
)


def test_field_pages_exist():
    assert len(FIELD_PAGES) > 5


@pytest.mark.parametrize("page", FIELD_PAGES, ids=lambda page: page.name)
def test_a_field_page_names_no_removed_storage_argument(page):
    assert "referenced_as" not in page.read_text(encoding="utf-8")


def test_the_type_checking_page_cites_the_current_decision():
    text = (DOCS / "reference" / "type-checking" / "index.md").read_text(
        encoding="utf-8"
    )

    cited = set(re.findall(r"ADR-(\d{4})", text))

    assert "0050" in cited
    assert "0038" not in cited


def test_the_defining_fields_page_has_no_section_for_a_second_style():
    text = (DOCS / "reference" / "fields" / "defining-fields.md").read_text(
        encoding="utf-8"
    )
    titles = [re.sub(r"\s*\{#.*\}$", "", line) for line, _ in headings(text)]

    assert titles
    assert [
        title for title in titles if re.search(r"\bstyle\b", title, re.IGNORECASE)
    ] == []
