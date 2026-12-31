"""The pilot pages follow the docs format, and each rule reports a page that does not."""

from __future__ import annotations

import subprocess
import sys

import pytest

from hooks.migration_guide import slug
from tests.docs.support import DOCS, REPO_ROOT, load_mkdocs_config
from tests.support.anchors import rendered_ids

sys.path.insert(0, str(REPO_ROOT / "scripts"))

import docs_format
from docs_format import (
    NAV,
    PAGES,
    WORDS,
    Fault,
    admonition_bodies,
    admonition_markers,
    changed_titles,
    code_language,
    compare_ids,
    fix,
    heading_case,
    heading_levels,
    headings,
    main,
    nav_case,
    nav_labels,
    nav_rules,
    page_lines,
    page_rules,
    pathway_classes,
    prose_uses,
    quoted_notes,
    read_marks,
    sentence_case,
    shell_tags,
    untagged_fences,
)

pytestmark = pytest.mark.no_test_domain

RULES = (
    untagged_fences,
    shell_tags,
    admonition_markers,
    admonition_bodies,
    quoted_notes,
    pathway_classes,
    heading_levels,
)
MARKS = {
    "Event": "lower",
    "Sourcing": "lower",
    "Work": "lower",
    "Unit": "lower",
    "Test": "lower",
    "Profile": "lower",
    "Per": "lower",
    "Tenant": "lower",
    "Page": "lower",
    "Pages": "lower",
    "A": "lower",
    "Observatory": "keep",
}


def _page(name: str) -> str:
    return (DOCS / name).read_text(encoding="utf-8")


def _lines(faults: list[Fault]) -> list[int]:
    return [fault.line for fault in faults]


# --- The pilot pages ----------------------------------------------------------


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.__name__)
def test_the_pilot_pages_follow_each_rule(rule):
    assert PAGES
    assert {page: rule(_page(page)) for page in PAGES} == {page: [] for page in PAGES}


def test_the_pilot_headings_are_in_sentence_case():
    marks = read_marks(WORDS)
    for page in PAGES:
        assert headings(_page(page)), f"{page} has no heading"
        assert heading_case(_page(page), marks) == [], page


def test_the_pilot_nav_labels_are_in_sentence_case():
    config = NAV.read_text(encoding="utf-8")
    labels = [label for _, _, label, page in nav_labels(config) if page in PAGES]

    assert labels == ["16. Process managers", "Multi-tenancy"]
    assert nav_case(config, read_marks(WORDS), PAGES) == []


def test_check_reports_nothing(capsys):
    assert main(["check"]) == 0
    assert capsys.readouterr().out == "Nothing to report.\n"


def _labels(entries: list) -> list[tuple[str, str | None]]:
    labels: list[tuple[str, str | None]] = []
    for entry in entries:
        if isinstance(entry, str):
            continue
        [(label, target)] = entry.items()
        if isinstance(target, str):
            labels.append((label, target))
        else:
            labels += [(label, None), *_labels(target)]
    return labels


def test_every_nav_label_is_read():
    config = NAV.read_text(encoding="utf-8")

    read = [(label, page) for _, _, label, page in nav_labels(config)]
    assert read
    assert read == _labels(load_mkdocs_config()["nav"])


# --- Lines --------------------------------------------------------------------


def test_front_matter_and_fenced_lines_are_not_text():
    text = "---\n# comment\n---\n# Title\n````md\n```\n# code\n```\n````\nend"

    assert [line.kind for line in page_lines(text)] == [
        *["front"] * 3,
        "text",
        "open",
        *["code"] * 3,
        "close",
        "text",
    ]


def test_an_inline_span_of_three_backticks_opens_no_fence():
    assert [line.kind for line in page_lines("```x```\ntext")] == ["text", "text"]


def test_a_fence_that_never_closes_is_refused():
    with pytest.raises(ValueError, match="'```python' never closes"):
        page_lines("```python\nx = 1\n")


# --- Code blocks --------------------------------------------------------------


@pytest.mark.parametrize("indent", ["", "    "])
def test_an_untagged_fence_is_reported_and_tagged_text(indent):
    text = f"Intro\n\n{indent}```\n{indent}a → b\n{indent}```\n"

    [fault] = untagged_fences(text)
    assert (fault.line, fault.fixed) == (3, f"{indent}```text")


def test_a_tagged_fence_and_the_fences_inside_it_are_accepted():
    assert untagged_fences("````text\n```\na → b\n```\n````\n") == []


@pytest.mark.parametrize(
    ("body", "language"),
    [
        ("order.confirm()", "python"),
        ("    order = Order()", "python"),
        ("[server]\nworkers = 2", "toml"),
        ('{"id": 1}', "json"),
        ("protean server --domain=shop", "shell"),
        ("$ pytest tests/", "shell"),
        ("1. HTTP request arrives", None),
        ("protean.engine.handle_message (Engine)\nnext line", None),
    ],
)
def test_the_language_of_an_untagged_body(body, language):
    assert code_language(body) == language


def test_an_untagged_fence_that_holds_code_is_left_for_a_person():
    text = "```\norder.confirm()\n```\n"

    [fault] = untagged_fences(text)
    assert "looks like python" in fault.message
    assert fix(text, [untagged_fences]) == text


@pytest.mark.parametrize(
    ("fence", "fixed"),
    [
        ("```bash", "```shell"),
        ("    ```sh", "    ```shell"),
        ('~~~bash title="run"', '~~~shell title="run"'),
    ],
)
def test_a_bash_or_sh_fence_is_reported(fence, fixed):
    closing = fence[: len(fence) - len(fence.lstrip())] + fence.lstrip()[:3]

    [fault] = shell_tags(f"{fence}\nls\n{closing}\n")
    assert (fault.line, fault.fixed) == (1, fixed)


@pytest.mark.parametrize("tag", ["shell", "console", "shell-session", "text"])
def test_another_fence_tag_is_accepted(tag):
    assert shell_tags(f"```{tag}\n```bash\n```\n") == []


# --- Admonitions --------------------------------------------------------------


@pytest.mark.parametrize(
    ("marker", "fixed"),
    [
        ("!!!note", "!!! note"),
        ("???note", "??? note"),
        ('    ???+note "Title"', '    ???+ note "Title"'),
    ],
)
def test_a_marker_with_no_space_is_reported(marker, fixed):
    [fault] = admonition_markers(f"{marker}\n")
    assert fault.fixed == fixed


def test_a_marker_with_a_space_or_inside_a_fence_is_accepted():
    text = "!!! note\n\n??? note\n\n???+ note\n\n```text\n!!!note\n```\n"

    assert admonition_markers(text) == []


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("!!! note\n   three\n", 2),
        ("!!! note\n     five\n", 2),
        ("!!! note\nnone\n", 2),
        ("!!!note\n   three\n", 2),
        ("!!! note\n\n  two\n", 3),
        ("!!! note\n    four\n\n   three\n", 4),
        ("!!! note\n    four\nnone\n", 3),
        ("    !!! note\n    none\n", 2),
        ("!!! note\n   ```text\n   a\n   ```\n", 2),
    ],
)
def test_a_body_at_the_wrong_indent_is_reported(text, line):
    assert _lines(admonition_bodies(text)) == [line]


@pytest.mark.parametrize(
    "text",
    [
        "!!! note\n    four\n\n    - item\n        nested\n\nAfter\n",
        '!!! note "Title only"\n\nAfter\n',
        '!!! note "Title only"',
        '??? example "x"\n\n    ```python\n  x = 1\n    ```\n\nAfter\n',
        "    !!! note\n        four\n\n    After\n",
    ],
)
def test_a_body_of_four_spaces_or_no_body_is_accepted(text):
    assert admonition_bodies(text) == []


@pytest.mark.parametrize("line", ["> **Note**", "> **Note:** text", "    > **Note:**"])
def test_a_block_quote_note_is_reported(line):
    assert quoted_notes(f"{line}\n") == [
        Fault(1, "write the note as a `!!! note` admonition")
    ]


def test_another_block_quote_is_accepted():
    text = "> **Notes on orders**\n> Note\n\n```text\n> **Note**\n```\n"

    assert quoted_notes(text) == []


# --- Pathway tags -------------------------------------------------------------


@pytest.mark.parametrize("name", ["cqrs", "es", "ddd"])
def test_a_pathway_class_without_the_tag_prefix_is_reported(name):
    text = '<span class="pathway-tag pathway-{}">X</span>'

    [fault] = pathway_classes(text.format(name))
    assert fault.fixed == text.format(f"tag-{name}")
    assert pathway_classes(fault.fixed) == []


# --- Heading levels -----------------------------------------------------------


def test_a_skipped_level_is_reported_and_its_siblings_move_with_it():
    text = "# A\n### B\n#### C\n### D\n## E\n### F\n"

    assert _lines(heading_levels(text)) == [2, 3, 4]
    assert fix(text, [heading_levels]) == "# A\n## B\n### C\n## D\n## E\n### F\n"


def test_a_step_back_and_a_code_comment_are_accepted():
    text = "# A\n## B\n### C\n## D\n```python\n#### comment\n```\n# E\n"

    assert heading_levels(text) == []


# --- Sentence case ------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Test Pages", "Test pages"),
        ("Event Sourcing", "Event sourcing"),
        ("The Event Sourcing Page", "The event sourcing page"),
        ("Page 1: Test Pages", "Page 1: Test pages"),
        ("Pages: a Test", "Pages: A test"),
        ("The Page: pytest Pages", "The page: pytest pages"),
        ("1. Test Pages", "1. Test pages"),
        ("`production` Profile", "`production` profile"),
        ("Pages: `production` Profile", "Pages: `production` profile"),
        ("Row: Page-Per-Tenant", "Row: Page-per-tenant"),
        ("When a Unit of Work Page", "When a Unit of Work page"),
        ("The Unit Test", "The unit test"),
        ("The Message DB Page", "The Message DB page"),
        ("StreamSubscription Pages", "StreamSubscription pages"),
        ("Enable DLQ Pages", "Enable DLQ pages"),
        ("On Protean's Page", "On Protean's page"),
        ("The Tenant's Page", "The tenant's page"),
        ("The Observatory Page", "The Observatory page"),
        ("Take A Test", "Take a test"),
        ("[Test Pages](./Test.md)", "[Test pages](./Test.md)"),
        ("The [Test Page][Page]", "The [test page][Page]"),
        ("The Page {#Test-Page}", "The page {#Test-Page}"),
        ('Test Page <span class="Page">ES</span>', None),
        ("Use Page.Test and `Page`", "Use Page.Test and `Page`"),
        (":material-page: Test Page", ":material-page: Test page"),
        ("pytest Pages", "pytest pages"),
    ],
)
def test_a_title_in_sentence_case(title, expected):
    expected = expected or 'Test page <span class="Page">ES</span>'

    converted, unmarked = sentence_case(title, MARKS)
    assert (converted, unmarked) == (expected, [])
    assert sentence_case(converted, MARKS) == (expected, [])


def test_a_word_with_no_mark_is_reported_and_kept():
    assert sentence_case("The Ledger Page", MARKS) == ("The Ledger page", ["Ledger"])

    [unmarked, case] = heading_case("## The Ledger Page\n", MARKS)
    assert unmarked == Fault(1, "'Ledger' has no mark in heading_words.csv")
    assert case.fixed == "## The Ledger page"


def test_only_the_nav_labels_of_the_given_pages_are_reported():
    config = (
        "site_name: The Test Page\n"
        "nav:\n"
        '  - "The Test Page": a.md\n'
        "  - The Test Page: b.md\n"
        "  - c.md\n"
        "plugins:\n"
        '  - "The Test Page": a.md\n'
    )

    [quoted, plain] = nav_case(config, MARKS, ["a.md", "b.md"])
    assert (quoted.line, quoted.fixed) == (3, '  - "The test page": a.md')
    assert (plain.line, plain.fixed) == (4, "  - The test page: b.md")
    assert nav_case(config, MARKS, ["c.md"]) == []


def test_the_fixes_repair_a_page_and_a_second_run_changes_nothing():
    text = (
        "# The Test Page\n\n### The Event\n\n!!!note\n    Text\n\n"
        "```bash\nls\n```\n\n```\na → b\n```\n"
    )
    rules = page_rules(MARKS)

    fixed = fix(text, rules)
    assert fixed == (
        "# The test page\n\n## The event\n\n!!! note\n    Text\n\n"
        "```shell\nls\n```\n\n```text\na → b\n```\n"
    )
    assert fix(fixed, rules) == fixed


def test_the_fixes_change_nothing_on_the_pilot_pages():
    marks = read_marks(WORDS)
    config = NAV.read_text(encoding="utf-8")

    for page in PAGES:
        assert fix(_page(page), page_rules(marks)) == _page(page)
    assert fix(config, nav_rules(marks)) == config


def test_a_change_of_case_keeps_the_heading_id():
    before = "# The Test Page\n\n## Pages: a Test\n"
    after = fix(before, page_rules(MARKS))

    assert after != before
    assert rendered_ids(after) == rendered_ids(before)
    assert [slug(title) for _, _, title in headings(after)] == [
        "the-test-page",
        "pages-a-test",
    ]


# --- The word list ------------------------------------------------------------


def test_a_mark_other_than_keep_or_lower_is_refused(tmp_path):
    path = tmp_path / "words.csv"
    path.write_text("word,mark,count,example heading\nPage,Lower,1,The Page\n")

    with pytest.raises(ValueError, match=r"not keep or lower for \['Page'\]"):
        read_marks(path)


def test_prose_uses_count_only_words_inside_a_sentence():
    text = (
        "# The Page\n\nPage one has a Page, a `Page`, a [Page](x.md) and a\n"
        "Page. Page two follows a Unit of Work.\n\n"
        "- **The Page**: the page\n\n| a Page |\n\n```text\na Page\n```\n"
    )

    uses = prose_uses(text)
    assert (uses["Page"], uses["page"], uses["Unit"]) == (2, 1, 0)


def test_words_adds_the_missing_rows_and_keeps_the_others(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    (docs / "adr").mkdir(parents=True)
    (docs / "a.md").write_text("# The Page Tempo\n\nSee the page in Tempo.\n")
    (docs / "adr" / "0001.md").write_text("# The Decision\n")
    (docs / "changelog.md").write_text("# The Release\n")
    nav = tmp_path / "mkdocs.yml"
    nav.write_text("nav:\n  - The Page Label: a.md\n  - The Ruling: adr/0001.md\n")
    path = tmp_path / "words.csv"
    path.write_text("word,mark,count,example heading\nLabel,keep,9,Old\n")
    for name, value in (
        ("REPO", tmp_path),
        ("DOCS", docs),
        ("NAV", nav),
        ("WORDS", path),
    ):
        monkeypatch.setattr(docs_format, name, value)

    assert main(["words"]) == 0
    assert path.read_text() == (
        "word,mark,count,example heading\n"
        "Label,keep,9,Old\n"
        "Page,lower,2,The Page Tempo\n"
        "Tempo,keep,1,The Page Tempo\n"
    )


def test_apply_fixes_the_pages_in_scope_and_lists_the_faults_left(
    tmp_path, monkeypatch, capsys
):
    page = tmp_path / "docs" / "a.md"
    page.parent.mkdir()
    page.write_text("# The Page\n\n> **Note** text\n")
    nav = tmp_path / "mkdocs.yml"
    nav.write_text("nav:\n  - The Page: a.md\n  - The Page: b.md\n")
    path = tmp_path / "words.csv"
    path.write_text("word,mark,count,example heading\nPage,lower,1,The Page\n")
    monkeypatch.setattr(docs_format, "REPO", tmp_path)
    monkeypatch.setattr(docs_format, "DOCS", page.parent)
    monkeypatch.setattr(docs_format, "NAV", nav)
    monkeypatch.setattr(docs_format, "WORDS", path)
    monkeypatch.setattr(docs_format, "PAGES", ("a.md",))

    assert main(["apply"]) == 1
    assert capsys.readouterr().out == (
        "docs/a.md:3: write the note as a `!!! note` admonition\n"
    )
    assert page.read_text() == "# The page\n\n> **Note** text\n"
    assert nav.read_text() == "nav:\n  - The page: a.md\n  - The Page: b.md\n"


# --- The compare commands -----------------------------------------------------


def test_a_title_changed_in_more_than_case_is_reported():
    before = "# The Page\n\n### One Test\n"

    assert changed_titles("a.md", before, "# The page\n\n## One test\n") == []
    assert changed_titles("a.md", before, "# The page\n\n## Two tests\n") == [
        "a.md: 'One Test' became 'Two tests'"
    ]
    assert changed_titles("a.md", before, "# The page\n") == [
        "a.md: 2 titles before and 1 after"
    ]
    assert changed_titles(
        "mkdocs.yml", "nav:\n  - A B: a.md", "nav:\n  - A c: a.md"
    ) == ["mkdocs.yml: 'A B' became 'A c'"]


def test_compare_text_reads_the_changes_since_the_branch_point(
    tmp_path, monkeypatch, capsys
):
    def git(*arguments: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(
            [
                "git",
                "-C",
                str(tmp_path),
                *identity,
                "-c",
                "commit.gpgsign=false",
                *arguments,
            ],
            check=True,
            capture_output=True,
        )

    page = tmp_path / "docs" / "a.md"
    page.parent.mkdir()
    page.write_text("# The Page\n")
    git("init", "-b", "main")
    git("add", "docs/a.md")
    git("commit", "-m", "Add a page")
    monkeypatch.setattr(docs_format, "REPO", tmp_path)

    page.write_text("# The page\n")
    assert main(["compare-text", "main"]) == 0

    page.write_text("# Another page\n")
    capsys.readouterr()
    assert main(["compare-text", "main"]) == 1
    assert "docs/a.md: 'The Page' became 'Another page'" in capsys.readouterr().out

    page.unlink()
    assert main(["compare-text", "main"]) == 1
    assert "docs/a.md: the page was added or removed" in capsys.readouterr().out


def test_compare_ids_reports_a_changed_id_and_a_missing_page(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    for site in (before, after):
        site.mkdir()
        (site / "a.html").write_text('<h1 id="a">A</h1><p id="x"></p><h2 id="b">B</h2>')
    assert compare_ids(before, after) == []

    (after / "a.html").write_text('<h1 id="a">A</h1><h3 id="c">B</h3>')
    (after / "new.html").write_text('<h1 id="new">New</h1>')
    assert compare_ids(before, after) == [
        "a.html: ['a', 'b'] became ['a', 'c']",
        "new.html: None became ['new']",
    ]


def test_compare_ids_refuses_a_folder_with_no_heading(tmp_path):
    with pytest.raises(ValueError, match="holds no page with a heading id"):
        compare_ids(tmp_path / "missing", tmp_path)
