from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.support.anchors import anchors, rendered_ids, slug

REPO = Path(__file__).resolve().parents[1]
FRAGMENTS = REPO / "changes"
MIGRATION_DIR = REPO / "docs" / "reference" / "migration"

VALID_CATEGORIES = {
    "added",
    "changed",
    "deprecated",
    "removed",
    "fixed",
    "security",
}

# A fragment declares a break with one of these markers. A passing mention of
# the word, as in "breaking `set_ttl` into two methods", declares nothing.
_DECLARES_BREAK = re.compile(
    r"^(?:\[[^\]]+\] )?\*\*Breaking\b|\*\*Breaking-change classification",
    re.MULTILINE,
)
# A `**Migration:**` link names one guide on the docs site and one anchor in it.
_GUIDE_URL = re.compile(
    r"https://docs\.proteanhq\.com/reference/migration/(v0-\d+)/#([^#\s]+)"
)
# The link text may hold one level of brackets, as in ``[`dict[str, int]` keys]``.
_MIGRATION_LINK = re.compile(
    r"\*\*Migration:\*\*\s*\[(?:[^\]\[]|\[[^\]]*\])+\]\(([^)]+)\)"
)
_MIGRATION_PARAGRAPH = re.compile(r"\*\*Migration:\*\*(.*?)(?:\n\s*\n|\Z)", re.DOTALL)
_LINK_TARGET = re.compile(r"\[(?:[^\]\[]|\[[^\]]*\])+\]\(([^)]+)\)")


def _migration_urls(text: str) -> list[str]:
    """Return the target of every link in each `**Migration:**` paragraph of ``text``."""
    return [
        url
        for paragraph in _MIGRATION_PARAGRAPH.findall(text)
        for url in _LINK_TARGET.findall(paragraph)
    ]


# These phrases describe a break even when the author did not call it one. Code
# that raises on an input it used to accept is a break. A fragment filed under
# `fixed` can still describe one. The list covers only work that is newly
# refused, so a phrase about accepting or reporting something stays out.
_SOUNDS_LIKE_A_BREAK = re.compile(
    r"\bnow (raises|rejects|fails|refuses|errors|stops|requires)\b"
    r"|\bno longer (accepts|works|starts|runs|stops|skips)\b",
    re.IGNORECASE,
)


def _fragments() -> list[Path]:
    return sorted(
        p
        for p in FRAGMENTS.glob("*.md")
        if p.name != "README.md" and not p.name.startswith(".")
    )


def _naming_problem(name: str) -> str | None:
    """Return what is wrong with a fragment's filename, or `None` when nothing is.

    A slug stem is allowed for a change with no issue, such as the Apache-2.0
    relicense, which was committed directly to main. Every other fragment names
    its issue.
    """
    parts = name.split(".")
    if len(parts) != 3:
        return name
    stem, category, _ = parts
    if not (stem.isdigit() or re.fullmatch(r"[a-z][a-z0-9-]*", stem)):
        return name
    if category not in VALID_CATEGORIES:
        return f"{name} (unknown category {category!r})"
    return None


@pytest.fixture(scope="module")
def fragments() -> list[Path]:
    """Return every queued fragment, which may be none.

    Assembling a release empties `changes/`, so an empty list is the normal
    state right after a release. An assertion that the list is non-empty would
    fail the first commit after each assembly.
    """
    return _fragments()


@pytest.fixture(scope="module")
def guide() -> str:
    return (MIGRATION_DIR / "v0-17.md").read_text(encoding="utf-8")


class TestFragmentNaming:
    def test_every_fragment_is_named_for_an_issue_and_category(self, fragments):
        # `changes/README.md` defines the naming convention.
        bad = [
            problem
            for p in fragments
            if (problem := _naming_problem(p.name)) is not None
        ]
        assert not bad, (
            f"Fragments must be named <issue>.<category>.md with a category from "
            f"{sorted(VALID_CATEGORIES)}: {bad}"
        )

    @pytest.mark.parametrize(
        "name",
        ["752.added.md", "plain-voice.changed.md", "license.changed.md"],
    )
    def test_a_slug_is_as_valid_a_stem_as_an_issue_number(self, name):
        """Accept both stem forms whatever `changes/` holds.

        The naming test sees only the fragments queued at the time. An earlier
        cleanup deleted a slug-named fragment as malformed. The cleanup treated
        only an issue number as a valid stem.
        """
        assert _naming_problem(name) is None

    @pytest.mark.parametrize(
        "name",
        [
            "PlainVoice.changed.md",  # A stem is lowercase.
            "plain_voice.changed.md",  # A stem joins words with hyphens.
            "752.md",  # A category is required.
            "752.improved.md",  # The category is outside VALID_CATEGORIES.
        ],
    )
    def test_a_name_outside_the_convention_is_caught(self, name):
        assert _naming_problem(name) is not None


class TestDeclaredBreaksReachTheMigrationGuide:
    def test_every_declared_break_links_to_a_migration_row_or_section(self, fragments):
        missing = [
            p.name
            for p in fragments
            if _DECLARES_BREAK.search(p.read_text(encoding="utf-8"))
            and not _MIGRATION_LINK.search(p.read_text(encoding="utf-8"))
        ]
        assert not missing, (
            "These fragments declare a breaking change but do not point at the "
            "migration row or section that tells a user what to do. Add a line:\n"
            "    **Migration:** [Section title](https://docs.proteanhq.com/"
            "reference/migration/v0-NN/#row-or-section-anchor)\n"
            f"Missing: {missing}"
        )

    def test_every_removal_with_a_migration_link_declares_the_break(self, fragments):
        undeclared = [
            p.name
            for p in fragments
            if p.name.endswith(".removed.md")
            and _MIGRATION_LINK.search(p.read_text(encoding="utf-8"))
            and not _DECLARES_BREAK.search(p.read_text(encoding="utf-8"))
        ]
        assert not undeclared, (
            "These fragments remove something a user must migrate off but do "
            f"not open with **Breaking.**: {undeclared}"
        )

    def test_every_migration_link_resolves_to_a_real_row_or_section(self, fragments):
        guides = {
            p.name: anchors(p.read_text(encoding="utf-8"))
            for p in MIGRATION_DIR.glob("v0-*.md")
        }
        assert guides, "no migration guides found"

        urls = [
            (p.name, url)
            for p in fragments
            for url in _migration_urls(p.read_text(encoding="utf-8"))
        ]
        broken = []
        for name, url in urls:
            match = _GUIDE_URL.fullmatch(url)
            if not match:
                broken.append(f"{name}: {url!r} is not a migration guide anchor")
                continue
            guide, anchor = f"{match.group(1)}.md", match.group(2)
            if guide not in guides:
                broken.append(f"{name}: no such guide {guide}")
            elif anchor not in guides[guide]:
                broken.append(f"{name}: {guide} has no row or section #{anchor}")

        assert not broken, (
            "Migration links must resolve to a real heading or row id in the guide "
            f"they name: {broken}"
        )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/reference/migration/v0-19/#who-is-affected",
        "https://docs.proteanhq.com/reference/migration/v0-19-notes/#who-is-affected",
        "https://docs.proteanhq.com/guides/v0-19/#who-is-affected",
        "https://docs.proteanhq.com/reference/migration/v0-19/?q=#x#who-is-affected",
        "https://docs.proteanhq.com/reference/migration/v0-19/",
    ],
)
def test_a_link_outside_a_guide_anchor_is_refused(url):
    assert _GUIDE_URL.fullmatch(url) is None


def test_every_link_of_a_migration_paragraph_is_checked():
    text = (
        "Text. (#1)\n\n**Migration:** [First](https://a/#one), "
        "[`dict[str, int]` keys](https://a/#two)\nand [Third](https://a/#three)\n\n"
        "[Unrelated](https://a/#four)\n"
    )

    assert _migration_urls(text) == [
        "https://a/#one",
        "https://a/#two",
        "https://a/#three",
    ]


class TestTheAuditedBreaksAreCovered:
    """Pin each change the release audit found missing from the migration guide.

    Each was missed once. A check on the guide's length would catch none of
    them.
    """

    @pytest.mark.parametrize(
        "topic",
        [
            "sanitiz",  # Length bounds apply after sanitization.
            "retention_maxlen",  # Trimming is on by default and can drop unread.
            "circuit_breaker_threshold",  # The breaker is on by default.
            "checks.subscriptions",  # The `/readyz` response shape changed.
            # Optimistic concurrency control raises on a version conflict.
            "ExpectedVersionError",
            "ObjectNotFoundError",  # `update()` on a non-persisted entity.
            # Subscriptions to `$all` wait at gaps in global positions.
            "gap_timeout_seconds",
            "target_broker",  # The outbox column is NOT NULL.
            "elasticsearch_dsl",  # `import elasticsearch_dsl` fails after the upgrade.
        ],
    )
    def test_guide_covers(self, guide, topic):
        assert topic in guide, (
            f"The 0.17 migration guide does not mention {topic!r}, which the "
            "release audit identified as a behaviour change users must act on."
        )


class TestAnchorsMatchWhatMkdocsPublishes:
    def test_repeated_headings_get_the_underscore_suffix(self):
        published = anchors(
            "## Who is affected\n## Who is affected\n## Who is affected\n"
        )
        assert published == {
            "who-is-affected",
            "who-is-affected_1",
            "who-is-affected_2",
        }

    def test_underscores_in_a_heading_survive(self):
        assert "retention_maxlen-trims-streams" in anchors(
            "## retention_maxlen trims streams\n"
        )

    def test_every_guides_repeated_headings_are_reachable(self):
        """Read v0-16, which repeats the "Who is affected" heading."""
        guide = (MIGRATION_DIR / "v0-16.md").read_text(encoding="utf-8")
        headings = [line for line in guide.splitlines() if line.startswith("#")]
        assert len(anchors(guide)) == len(headings), (
            "one anchor per heading; a collapsed duplicate makes a real section "
            "unlinkable and the link test would reject a valid link to it"
        )

    def test_a_hash_inside_a_fenced_block_is_not_a_heading(self):
        published = anchors(
            "## Real heading\n"
            "```python\n"
            "# ValidationError: string has 17 characters after sanitization\n"
            "```\n"
            "~~~bash\n"
            "# protean server\n"
            "~~~\n"
        )
        assert published == {"real-heading"}

    def test_a_row_id_is_an_anchor(self):
        published = anchors(
            "| What changed | Error or symptom | Fix |\n"
            "| --- | --- | --- |\n"
            "| **`List` enforces bounds**{#list-enforces-bounds} | x | y |\n"
        )
        assert published == {"list-enforces-bounds"}

    def test_a_row_id_inside_a_fenced_block_is_not_an_anchor(self):
        assert anchors("```markdown\n| **x**{#row} | y |\n```\n") == set()

    def test_the_row_id_model_agrees_with_python_markdown(self):
        """Compare `anchors` with the ids python-markdown renders for a page.

        `toc` collects the row ids before it slugs the headings, so the `## Foo`
        heading after the `foo` row publishes `foo_1`. python-markdown reads the
        unescaped `__` in the `{#dunder}` row as bold markup and drops the id.
        """
        page = (
            "1. **Run Python 3.12**{#python} before you upgrade.\n\n"
            "| What changed | Error or symptom | Fix |\n"
            "| --- | --- | --- |\n"
            "| **Foo**{#foo} | x | y |\n"
            "| **Bar**{ #bar } | x | y |\n"
            "| **`__all__`**{#declare-\\_\\_all\\_\\_} | x | y |\n"
            "| **`__init__`**{#dunder-__init__} | x | y |\n\n"
            "## Foo\n\n"
            "## Qux {#quux}\n\n"
            "```markdown\n| **Baz**{#baz} | x | y |\n```\n"
        )

        assert anchors(page) == rendered_ids(page)
        assert anchors(page) == {
            "python",
            "foo",
            "bar",
            "declare-__all__",
            "foo_1",
            "quux",
        }

    def test_a_code_comment_cannot_steal_a_real_heading_s_anchor(self):
        published = anchors("```bash\n# Before\n```\n## Before\n## Before\n")
        assert published == {"before", "before_1"}

    @pytest.mark.parametrize(
        "heading,expected",
        [
            ("## --dialects", "-dialects"),
            ("## String columns used as keys", "string-columns-used-as-keys"),
            ("## retention_maxlen trims streams", "retention_maxlen-trims-streams"),
            ("## `protean db setup`", "protean-db-setup"),
            ("## Who is affected?", "who-is-affected"),
            ("## Upgrading from 0.16", "upgrading-from-016"),
        ],
        ids=[
            "leading-hyphens",
            "plain-words",
            "underscore",
            "backticks",
            "question-mark",
            "version-dot",
        ],
    )
    def test_a_heading_slugs_the_way_the_page_publishes_it(self, heading, expected):
        """`anchors` returns the anchor python-markdown publishes for each heading.

        python-markdown collapses a run of hyphens and never trims it, so
        `## --dialects` publishes `#-dialects`.
        """
        assert anchors(heading) == {expected}

    def test_the_slug_model_agrees_with_python_markdown(self):
        """Compare `slug` with python-markdown's own `slugify`.

        Two lines in `slug` repeat the code of `slugify`. This test fails
        when one of the two changes and the other does not.
        """
        slugify = pytest.importorskip("markdown.extensions.toc").slugify

        titles = [
            "--dialects",
            "-leading",
            "trailing-",
            "String columns used as keys",
            "retention_maxlen trims streams",
            "`protean db setup`",
            "Who is affected?",
            "Upgrading from 0.16",
            "A  B   C",
            "*emphasis* and _more_",
        ]
        for title in titles:
            assert slug(title) == slugify(title, "-"), title

    @pytest.mark.parametrize(
        "guide", sorted(MIGRATION_DIR.glob("v0-*.md")), ids=lambda p: p.name
    )
    def test_the_computed_anchors_match_the_published_ones(self, guide):
        """Compare `anchors` with the ids python-markdown renders for each guide.

        The link tests in this file run on `anchors`, which needs no renderer.
        When it differs from the renderer, they pass broken links or fail valid
        ones.
        """
        text = guide.read_text(encoding="utf-8")
        assert anchors(text) == rendered_ids(text)

    @pytest.mark.parametrize(
        "guide", sorted(MIGRATION_DIR.glob("v0-*.md")), ids=lambda p: p.name
    )
    def test_every_link_within_a_guide_resolves(self, guide):
        text = guide.read_text(encoding="utf-8")
        published = anchors(text)

        broken = sorted(set(re.findall(r"\]\(#([^)]+)\)", text)) - published)
        assert not broken

    @pytest.mark.parametrize(
        "page,published",
        [
            (
                (
                    "````markdown\n```python\n## Inner\n```\n## Still inside\n````\n"
                    "```python\nx\n```python\n## Inside\n```\n## Real\n"
                ),
                {"real"},
            ),
            ("```\n## A\n````\n## B\n```\n## C\n", {"c"}),
            ("```\n## A\n  ```\n## B\n```\n## C\n", {"c"}),
            ("```\n~~~\n## Inside\n```\n## Out\n", {"out"}),
        ],
        ids=["info-string", "longer-run", "indented-run", "other-character"],
    )
    def test_a_fence_closes_only_on_its_own_run(self, page, published):
        assert anchors(page) == rendered_ids(page) == published

    @pytest.mark.parametrize(
        "page,published",
        [
            ("## Foo {#bar}\n\n## Bar\n", {"bar", "bar_1"}),
            ("## Foo\n\n## Renamed {#foo}\n", {"foo", "foo_1"}),
        ],
        ids=["id-first", "id-second"],
    )
    def test_a_heading_id_reserves_its_anchor(self, page, published):
        assert anchors(page) == rendered_ids(page) == published


class TestFragmentLinksSurviveAssembly:
    """Assembly copies fragment links into the repository-root `CHANGELOG.md`.

    A path relative to `docs/` resolves there against the repository root.
    `reference/adapters/database/mysql.md` then points at a directory that does
    not exist. The link works in the fragment. In the changelog, on GitHub and
    on PyPI, it returns 404.
    """

    def test_every_link_is_absolute_or_an_anchor(self, fragments):
        offenders = []
        for p in fragments:
            for target in re.findall(r"\]\(([^)]+)\)", p.read_text(encoding="utf-8")):
                if target.startswith(("http://", "https://", "#")):
                    continue
                offenders.append(f"{p.name}: {target}")

        assert not offenders, (
            "Link to the published docs site instead, the way every other "
            f"fragment does: {offenders}"
        )


class TestABreakCannotHideInProse:
    """Require a declaration or a migration link for a break described in prose."""

    def test_a_fragment_describing_a_refusal_declares_it(self, fragments):
        undeclared = []
        for p in fragments:
            text = p.read_text(encoding="utf-8")
            match = _SOUNDS_LIKE_A_BREAK.search(text)
            if not match:
                continue
            if _DECLARES_BREAK.search(text) or _MIGRATION_LINK.search(text):
                continue
            undeclared.append(f"{p.name}: says {match.group(0)!r}")

        assert not undeclared, (
            "These fragments describe something that now refuses work it used to "
            "accept, without declaring a break or pointing at a migration row "
            "or section. An upgrader reading the category takes them as safe.\n"
            "Add either a `**Breaking...**` line or a `**Migration:**` link:\n  "
            + "\n  ".join(undeclared)
        )

    def test_the_phrase_list_catches_the_case_that_got_through(self):
        """Match the wording of a break that a fragment never declared.

        Config that was silently ignored began failing start-up. Its fragment
        mentioned the new error and never called it breaking (#1304).
        """
        assert _SOUNDS_LIKE_A_BREAK.search(
            "a bool there now raises a ConfigurationError"
        )
        assert _SOUNDS_LIKE_A_BREAK.search("the old shape no longer works")
        # The space and the two hyphens before a CLI flag become one hyphen.
        assert anchors("## `protean new --pretend` is now `--dry-run`") == {
            "protean-new-pretend-is-now-dry-run"
        }
        # A break can also read as a check that no longer prevents something.
        assert _SOUNDS_LIKE_A_BREAK.search(
            "a failing method no longer stops its siblings"
        )
        # The pattern skips a fragment that adds an ability or changes a report.
        assert not _SOUNDS_LIKE_A_BREAK.search("`set_ttl` now accepts a string")
        assert not _SOUNDS_LIKE_A_BREAK.search(
            "the probe now reports per-partition lag"
        )
