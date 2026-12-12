from __future__ import annotations

import re
from pathlib import Path

import pytest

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
    r"^\*\*Breaking\b|\*\*Breaking-change classification", re.MULTILINE
)
_MIGRATION_LINK = re.compile(r"\*\*Migration:\*\*\s*\[[^\]]+\]\(([^)]+)\)")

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


def _anchors(text: str) -> set[str]:
    """Return every anchor mkdocs publishes for the headings in a document.

    The guides repeat a "Who is affected" heading for each change. mkdocs
    appends `_1`, `_2` and so on to each repeat, with the underscore of
    python-markdown's `toc`. GitHub's renderer uses a hyphen, and the published
    links do not resolve against it. A set of slugs would collapse the repeats.
    It would then reject `#who-is-affected_3` as a broken link. That anchor is
    the only way to reach the fourth section.
    """
    anchors: set[str] = set()
    fence: str | None = None
    for line in text.splitlines():
        # A `#` inside a fenced block starts a shell prompt or a Python comment.
        # Counting it as a heading invents an anchor mkdocs never publishes, so
        # a link to it passes. When its slug matches a real heading, it also
        # takes the base name and pushes the real section to `_1`.
        stripped = line.lstrip()
        if fence is None:
            if stripped.startswith(("```", "~~~")):
                fence = stripped[:3]
                continue
        else:
            if stripped.startswith(fence):
                fence = None
            continue

        if not line.startswith("#"):
            continue
        title = line.lstrip("#").strip()
        # The two lines below copy `markdown.extensions.toc.slugify` with the
        # default `-` separator. They keep its order: strip the punctuation,
        # trim, lower, then collapse each run of hyphens and spaces into one
        # separator. The separator is never trimmed, so a heading naming a CLI
        # flag (`--dialects`) publishes `-dialects`. With another order, or
        # with the boundary hyphen trimmed, these slugs differ from the
        # published anchors, and the link test passes links that return 404.
        slug = re.sub(r"[^\w\s-]", "", title).strip().lower()
        slug = re.sub(r"[-\s]+", "-", slug)
        candidate, repeat = slug, 0
        while candidate in anchors:
            repeat += 1
            candidate = f"{slug}_{repeat}"
        anchors.add(candidate)
    return anchors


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
    def test_every_declared_break_links_to_a_migration_section(self, fragments):
        missing = [
            p.name
            for p in fragments
            if _DECLARES_BREAK.search(p.read_text(encoding="utf-8"))
            and not _MIGRATION_LINK.search(p.read_text(encoding="utf-8"))
        ]
        assert not missing, (
            "These fragments declare a breaking change but do not point at the "
            "migration section that tells a user what to do. Add a line:\n"
            "    **Migration:** [Section title](https://docs.proteanhq.com/"
            "reference/migration/v0-NN/#section-anchor)\n"
            f"Missing: {missing}"
        )

    def test_every_removal_with_a_migration_link_declares_the_break(self, fragments):
        removals = [p for p in fragments if p.name.endswith(".removed.md")]
        assert removals, "no removed fragments to check"

        undeclared = [
            p.name
            for p in removals
            if _MIGRATION_LINK.search(p.read_text(encoding="utf-8"))
            and not _DECLARES_BREAK.search(p.read_text(encoding="utf-8"))
        ]
        assert not undeclared, (
            "These fragments remove something a user must migrate off but do "
            f"not open with **Breaking.**: {undeclared}"
        )

    def test_every_migration_link_resolves_to_a_real_section(self, fragments):
        guides = {
            p.name: _anchors(p.read_text(encoding="utf-8"))
            for p in MIGRATION_DIR.glob("v0-*.md")
        }
        assert guides, "no migration guides found"

        broken = []
        for p in fragments:
            match = _MIGRATION_LINK.search(p.read_text(encoding="utf-8"))
            if not match:
                continue
            url = match.group(1)
            if "#" not in url:
                broken.append(f"{p.name}: link has no anchor")
                continue
            path_part, anchor = url.rsplit("#", 1)
            version = re.search(r"v0-\d+", path_part.replace("/", "-"))
            if not version:
                broken.append(f"{p.name}: cannot tell which guide {url!r} means")
                continue
            guide = f"{version.group(0)}.md"
            if guide not in guides:
                broken.append(f"{p.name}: no such guide {guide}")
            elif anchor not in guides[guide]:
                broken.append(f"{p.name}: {guide} has no section #{anchor}")

        assert not broken, (
            "Migration links must resolve to a real heading in the guide they "
            f"name: {broken}"
        )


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
        anchors = _anchors(
            "## Who is affected\n## Who is affected\n## Who is affected\n"
        )
        assert anchors == {
            "who-is-affected",
            "who-is-affected_1",
            "who-is-affected_2",
        }

    def test_underscores_in_a_heading_survive(self):
        assert "retention_maxlen-trims-streams" in _anchors(
            "## retention_maxlen trims streams\n"
        )

    def test_every_guides_repeated_headings_are_reachable(self):
        """Read v0-16, which repeats the "Who is affected" heading."""
        guide = (MIGRATION_DIR / "v0-16.md").read_text(encoding="utf-8")
        headings = [line for line in guide.splitlines() if line.startswith("#")]
        assert len(_anchors(guide)) == len(headings), (
            "one anchor per heading; a collapsed duplicate makes a real section "
            "unlinkable and the link test would reject a valid link to it"
        )

    def test_a_hash_inside_a_fenced_block_is_not_a_heading(self):
        anchors = _anchors(
            "## Real heading\n"
            "```python\n"
            "# ValidationError: string has 17 characters after sanitization\n"
            "```\n"
            "~~~bash\n"
            "# protean server\n"
            "~~~\n"
        )
        assert anchors == {"real-heading"}

    def test_a_code_comment_cannot_steal_a_real_heading_s_anchor(self):
        anchors = _anchors("```bash\n# Before\n```\n## Before\n## Before\n")
        assert anchors == {"before", "before_1"}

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
        """`_anchors` returns the anchor python-markdown publishes for each heading.

        python-markdown collapses a run of hyphens and never trims it, so
        `## --dialects` publishes `#-dialects`.
        """
        assert _anchors(heading) == {expected}

    def test_the_slug_model_agrees_with_python_markdown(self):
        """Compare `_anchors` with python-markdown's own `slugify`.

        Two lines in `_anchors` repeat the code of `slugify`. This test fails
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
            assert _anchors(f"## {title}") == {slugify(title, "-")}, title

    def test_the_computed_anchors_match_the_published_ones(self):
        """Check each guide's anchor count against its heading lines.

        `_anchors()` copies the anchor rules of mkdocs. When the copy differs
        from mkdocs, the link tests in this file pass broken links or fail valid
        ones. A real `mkdocs build` matched each guide's anchors exactly when
        this test was written. This test compares counts per guide, so it needs
        no site build in the test suite.
        """
        counts = {
            p.name: len(_anchors(p.read_text(encoding="utf-8")))
            for p in MIGRATION_DIR.glob("v0-*.md")
        }
        for name, count in counts.items():
            headings = [
                line
                for line in (MIGRATION_DIR / name)
                .read_text(encoding="utf-8")
                .splitlines()
                if line.startswith("#")
            ]
            assert count <= len(headings), (
                f"{name}: {count} anchors from {len(headings)} `#` lines. More "
                "anchors than lines starting with `#` means the parser invented "
                "one."
            )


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
            "accept, without declaring a break or pointing at a migration "
            "section. An upgrader reading the category takes them as safe.\n"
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
        assert _anchors("## `protean new --pretend` is now `--dry-run`") == {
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
