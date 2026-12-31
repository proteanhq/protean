"""A migration guide is built from its page and one file per entry."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from hooks.migration_guide import (
    ENTRIES,
    GUIDES,
    MigrationEntryError,
    assemble,
    on_page_markdown,
    unfenced_lines,
)
from tests.docs.support import load_mkdocs_config
from tests.support.anchors import anchors

pytestmark = pytest.mark.no_test_domain

PAGE = """\
# Migrating to 9.9

1. **Migrate the data.**
    <!-- migration-checklist: migrate-data -->

## Changes

### Fields

| What changed | Error or symptom | Fix |
| --- | --- | --- |
<!-- migration-table: fields -->

<!-- migration-sections -->

---

## For adapter authors
"""

ROW = """\
---
table: fields
---
**A `str` field changed**

First sentence.
Second sentence.

---fix---

Change it.
Then test it.
"""

SECTION = """\
---
section: true
checklist: migrate-data
---
## Convert the columns

Run the steps.
"""

# The `##` headings each guide keeps on its page.
HAND_WRITTEN = {"## Upgrade checklist", "## Changes", "## For adapter authors"}


@pytest.fixture
def build(tmp_path):
    """Build a page from ``{file name: text}`` entries."""

    def _build(files: dict[str, str], page: str = PAGE) -> str:
        guide = tmp_path / "v9-9.md"
        guide.write_text(page, encoding="utf-8")
        folder = tmp_path / "entries" / "v9-9"
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")
        return assemble(guide, tmp_path / "entries")

    return _build


def _with(text: str, *fields: str) -> str:
    return text.replace("---\n", "---\n" + "".join(f"{f}\n" for f in fields), 1)


class TestAssemble:
    def test_a_row_joins_its_lines_and_takes_its_anchor_from_the_file_name(self, build):
        page = build({"a-str-field.md": ROW})

        assert (
            "| --- | --- | --- |\n"
            "| **A `str` field changed**{#a-str-field} | First sentence. Second "
            "sentence. | Change it. Then test it. |\n"
        ) in page
        assert "a-str-field" in anchors(page)

    def test_an_anchor_with_two_underscores_is_escaped(self, build):
        page = build({"declare-__all__.md": ROW})

        assert r"{#declare-\_\_all\_\_}" in page
        assert "declare-__all__" in anchors(page)

    def test_a_section_goes_to_the_sections_marker_and_the_checklist(self, build):
        page = build({"convert-the-columns.md": SECTION})

        assert "    - [Convert the columns](#convert-the-columns)\n" in page
        assert "## Convert the columns\n\nRun the steps.\n\n---\n" in page

    def test_a_rule_separates_two_sections(self, build):
        other = SECTION.replace("Convert the columns", "Drop the columns")
        page = build({"convert-the-columns.md": SECTION, "drop-the-columns.md": other})

        assert "Run the steps.\n\n---\n\n## Drop the columns" in page

    def test_a_checklist_link_takes_its_own_text(self, build):
        entry = _with(SECTION, "checklist_text: The columns")

        page = build({"convert-the-columns.md": entry})

        assert "- [The columns](#convert-the-columns)" in page

    def test_a_row_can_have_a_checklist_link(self, build):
        page = build({"a-row.md": _with(ROW, "checklist: migrate-data")})

        assert "    - [A `str` field changed](#a-row)\n" in page

    def test_a_section_heading_can_declare_its_anchor(self, build):
        entry = SECTION.replace("the columns", "the columns {#columns}")

        page = build({"columns.md": entry})

        assert "- [Convert the columns](#columns)" in page

    def test_entries_with_no_order_follow_the_ordered_ones_by_file_name(self, build):
        page = build(
            {
                "b.md": ROW,
                "a.md": ROW,
                "second.md": _with(ROW, "order: 20"),
                "third.md": _with(ROW, "order: 100"),
            }
        )

        assert re.findall(r"\{#(.+?)\}", page) == ["second", "third", "a", "b"]

    def test_a_page_with_no_markers_and_no_entries_is_unchanged(self, build):
        assert build({}, page="# Old guide\n") == "# Old guide\n"

    @pytest.mark.parametrize("guide", ["v0-15", "v0-16", "v0-17", "v0-18"])
    def test_a_released_guide_is_unchanged(self, guide):
        page = GUIDES / f"{guide}.md"

        assert assemble(page) == page.read_text(encoding="utf-8")


class TestRefusedEntries:
    @pytest.mark.parametrize(
        ("name", "text", "message"),
        [
            ("a.md", "**Title**\n", "does not start with front matter"),
            ("a.md", "---\n: [\n---\n", "is not YAML"),
            ("a.md", "---\n---\n", "has no fields"),
            ("a.md", _with(ROW, "colour: red"), "unknown field colour"),
            ("a.md", _with(ROW, "section: true"), "one of `table` and `section"),
            ("a.md", ROW.replace("table: fields", "order: 1"), "one of `table` and"),
            ("a.md", SECTION.replace("true", "false"), "takes only `true`"),
            ("a.md", ROW.replace("table: fields", "table: 3"), "`table` takes text"),
            ("a.md", _with(ROW, "order: first"), "`order` takes a whole number"),
            ("a.md", _with(ROW, "checklist_text: Text"), "needs `checklist`"),
            ("a.md", ROW.replace("---fix---", ""), "has no `---fix---` line"),
            ("a.md", ROW.partition("Change it")[0], "one is missing"),
            ("a.md", ROW.replace("**", ""), "does not open with a bold title"),
            ("a.md", ROW.replace("Then", "\nThen"), "holds one paragraph"),
            ("a.md", ROW.replace("Change it", "Use `a | b`"), "ends the table cell"),
            ("a.md", SECTION, "name the file convert-the-columns.md"),
            ("a.md", SECTION.replace("## ", "### "), "opens with its `##` heading"),
            (
                "convert-the-columns.md",
                SECTION + "\n## Another\n",
                "opens with its `##` heading",
            ),
            (
                "a.md",
                ROW.replace("table: fields", "table: filds"),
                "no marker for table filds",
            ),
            (
                "convert-the-columns.md",
                SECTION.replace("migrate-data", "later"),
                "no marker for checklist later",
            ),
            ("changes.md", ROW, "repeated anchor changes"),
            ("a.md", ROW.replace("fields", '""', 1), "`table` takes text"),
            ("a.md", _with(ROW, 'checklist: ""'), "`checklist` takes text"),
            ("a row.md", ROW, "name the file <anchor>.md"),
            ("a.b.md", ROW, "name the file <anchor>.md"),
            ("a.markdown", ROW, "name the file <anchor>.md"),
            (
                "use-str.md",
                SECTION.replace("Convert the columns", "Use <code>str</code>"),
                "declare its anchor, as in `## Heading {#use-str}`",
            ),
            (
                "use-all.md",
                SECTION.replace("Convert the columns", "Use __all__"),
                "declare its anchor",
            ),
        ],
    )
    def test_the_build_raises(self, build, name, text, message):
        with pytest.raises(MigrationEntryError, match=re.escape(message)):
            build({name: text})

    def test_two_entries_cannot_declare_one_anchor(self, build):
        entry = SECTION + "\n### Steps {#a-row}\n"

        with pytest.raises(MigrationEntryError, match="repeated anchor a-row"):
            build({"a-row.md": ROW, "convert-the-columns.md": entry})

    def test_entries_for_a_page_with_no_markers_are_refused(self, build):
        with pytest.raises(MigrationEntryError, match="no marker for table fields"):
            build({"a.md": ROW}, page="# Old guide\n")

    def test_a_marker_that_repeats_is_refused(self, build):
        with pytest.raises(MigrationEntryError, match="repeated marker sections"):
            build({}, page=PAGE + "\n<!-- migration-sections -->\n")

    @pytest.mark.parametrize(
        "marker", ["<!-- migration-table: Fields -->", "<!-- migration-section -->"]
    )
    def test_a_misspelled_marker_is_refused(self, build, marker):
        with pytest.raises(MigrationEntryError, match=f"unknown marker {marker}"):
            build({}, page=f"{PAGE}\n{marker}\n")


class TestTheDocsBuild:
    def test_the_hook_runs_before_the_other_hooks(self):
        assert load_mkdocs_config()["hooks"][0] == "hooks/migration_guide.py"

    def test_the_hook_fills_a_migration_guide_only(self):
        guide = GUIDES / "v0-19.md"
        source = guide.read_text(encoding="utf-8")

        def built(path: Path) -> str:
            page = SimpleNamespace(file=SimpleNamespace(abs_src_path=str(path)))
            return on_page_markdown(source, page, None, None)

        assert built(guide) == assemble(guide) != source
        assert built(GUIDES.parent / "v0-19.md") == source

    def test_the_hook_fills_a_guide_reached_through_a_symlink(self, tmp_path):
        guide = GUIDES / "v0-19.md"
        (tmp_path / "docs").symlink_to(GUIDES.parents[1])
        path = tmp_path / "docs" / "guides" / "migration" / "v0-19.md"
        page = SimpleNamespace(file=SimpleNamespace(abs_src_path=str(path)))

        built = on_page_markdown(guide.read_text(encoding="utf-8"), page, None, None)

        assert built == assemble(guide)


def _guides_with_entries() -> list[str]:
    return sorted(folder.name for folder in ENTRIES.iterdir() if folder.is_dir())


class TestTheGuidesUseEntryFiles:
    def test_the_0_19_guide_has_entries(self):
        assert "v0-19" in _guides_with_entries()

    @pytest.mark.parametrize("guide", _guides_with_entries())
    def test_the_page_holds_no_entry(self, guide):
        """A row or a section written on the page conflicts with other pull requests."""
        lines = unfenced_lines((GUIDES / f"{guide}.md").read_text(encoding="utf-8"))

        rows = [line for line in lines if re.match(r"\|.*\{\s*#", line)]
        sections = {line for line in lines if line.startswith("## ")} - HAND_WRITTEN
        assert not rows, "move each row to a file in changes/migration/"
        assert not sections, "move each section to a file in changes/migration/"

    @pytest.mark.parametrize("guide", _guides_with_entries())
    def test_each_table_on_the_page_holds_only_its_marker(self, guide):
        page = (GUIDES / f"{guide}.md").read_text(encoding="utf-8")

        markers = re.findall(r"<!-- migration-table: .+ -->", page)
        alone = re.findall(
            r"^\| --- \| --- \| --- \|\n(<!-- migration-table: .+ -->)(?=\n\n|\n?\Z)",
            page,
            re.MULTILINE,
        )
        assert markers
        assert alone == markers
