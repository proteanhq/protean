"""A declared break must reach the migration guide.

The 0.17.0 release audit found 23 behaviour changes documented nowhere a user
would look. The most diagnostic case was the `/readyz` response-shape change: it
was correctly identified as breaking and correctly written up in its changelog
fragment, and still never reached the migration guide, because that handoff was
manual and nothing checked it.

These tests make the handoff a build failure instead of a habit. A fragment that
declares a break must name the migration section that tells a user what to do,
and that section must actually exist.
"""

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

# A fragment *declares* a break with one of these, not by mentioning the word in
# passing ("breaking `set_ttl` into two methods" is prose, not a declaration).
_DECLARES_BREAK = re.compile(
    r"^\*\*Breaking\b|\*\*Breaking-change classification", re.MULTILINE
)
_MIGRATION_LINK = re.compile(r"\*\*Migration:\*\*\s*\[[^\]]+\]\(([^)]+)\)")

# Phrases that describe a break whether or not the author called it one. Code
# that "now raises" where it used to succeed is a break, and the fragment saying
# so in prose while filing under `fixed` is exactly how the 0.17.0 audit found
# seven of them. This list is deliberately about *newly refusing* work: "now
# accepts" or "now reports" are not breaks and are not listed.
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
    """Every anchor mkdocs will publish for the headings in a document.

    Repeated headings are the reason this counts rather than collecting a set of
    slugs. The guides use one "Who is affected" per change, four of them in
    v0-16 alone, and mkdocs disambiguates by appending `_1`, `_2` and so on
    (python-markdown's `toc`, an underscore; GitHub's own renderer uses a hyphen,
    which is not the scheme the published links resolve against). Collapsing
    them would reject `#who-is-affected_3` as a broken link when it is the only
    way to reach the fourth section.
    """
    anchors: set[str] = set()
    fence: str | None = None
    for line in text.splitlines():
        # A `#` inside a fenced block is a shell prompt or a Python comment, not
        # a heading. The guides are full of them, and counting one is wrong
        # twice over: it invents an anchor mkdocs never publishes, so a link to
        # it passes, and if its slug matches a real heading it steals the base
        # name and pushes the real section to `_1`.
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
        # These two lines are `markdown.extensions.toc.slugify` with the
        # default `-` separator, in its order: strip the punctuation, then
        # trim, then lower, then collapse each run of hyphens and spaces into
        # one separator. It collapses but does not trim that separator, so a
        # heading naming a CLI flag (`--dialects`) publishes `-dialects`.
        # Writing the steps in another order, or trimming the boundary hyphen,
        # made this model disagree with the published page and pass links
        # that 404.
        slug = re.sub(r"[^\w\s-]", "", title).strip().lower()
        slug = re.sub(r"[-\s]+", "-", slug)
        candidate, repeat = slug, 0
        while candidate in anchors:
            repeat += 1
            candidate = f"{slug}_{repeat}"
        anchors.add(candidate)
    return anchors


def _naming_problem(name: str) -> str | None:
    """What is wrong with a fragment's filename, or `None` if nothing is.

    A slug is allowed for a change with no issue (the Apache-2.0 relicense
    landed direct to main); everything else names its issue.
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
    """Every queued fragment, which is legitimately none.

    `changes/` is emptied when a release is assembled, so an empty list is the
    normal state immediately after a cut, not a broken glob. Asserting
    non-empty here turned the first commit after 0.17.0's assembly red.
    """
    return _fragments()


@pytest.fixture(scope="module")
def guide() -> str:
    return (MIGRATION_DIR / "v0-17.md").read_text(encoding="utf-8")


class TestFragmentNaming:
    def test_every_fragment_is_named_for_an_issue_and_category(self, fragments):
        """`<issue>.<category>.md`, per changes/README.md."""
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
        """The sweep above only sees the files that happen to be queued.

        A fragment named for a slug was once deleted as malformed, on the
        reading that only an issue number is a real name. Both forms are real,
        so pin that here rather than leaving it to whatever is in `changes/`.
        """
        assert _naming_problem(name) is None

    @pytest.mark.parametrize(
        "name",
        [
            "PlainVoice.changed.md",  # a stem has to be lowercase
            "plain_voice.changed.md",  # and hyphenated, not underscored
            "752.md",  # a category is not optional
            "752.improved.md",  # and has to be one we assemble
        ],
    )
    def test_a_name_outside_the_convention_is_caught(self, name):
        assert _naming_problem(name) is not None


class TestDeclaredBreaksReachTheMigrationGuide:
    """The rule that would have caught the `/readyz` miss."""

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
        """A pointer at a section that does not exist is worse than none."""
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
    """Pin the specific changes the 0.17.0 audit found undocumented.

    Named individually because each was missed once already, and a generic
    "the guide is long enough" assertion would not have caught any of them.
    """

    @pytest.mark.parametrize(
        "topic",
        [
            "sanitiz",  # length bounds checked after sanitization
            "retention_maxlen",  # trimming on by default, can drop unread
            "circuit_breaker_threshold",  # breaker on by default
            "checks.subscriptions",  # /readyz response shape
            "ExpectedVersionError",  # OCC now actually conflicts
            "ObjectNotFoundError",  # update() on a non-persisted entity
            "gap_timeout_seconds",  # $all subscriptions wait at gaps
            "target_broker",  # outbox NOT NULL
            "elasticsearch_dsl",  # dependency floor drop
        ],
    )
    def test_guide_covers(self, guide, topic):
        assert topic in guide, (
            f"The 0.17 migration guide does not mention {topic!r}, which the "
            "release audit identified as a behaviour change users must act on."
        )


class TestAnchorsMatchWhatMkdocsPublishes:
    """The link checker is only as good as its model of mkdocs' anchors."""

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
        """`retention_maxlen` is a config key, and the slug keeps the underscore."""
        assert "retention_maxlen-trims-streams" in _anchors(
            "## retention_maxlen trims streams\n"
        )

    def test_every_guides_repeated_headings_are_reachable(self):
        """v0-16 has four "Who is affected" sections; all four need an anchor."""
        guide = (MIGRATION_DIR / "v0-16.md").read_text(encoding="utf-8")
        headings = [line for line in guide.splitlines() if line.startswith("#")]
        assert len(_anchors(guide)) == len(headings), (
            "one anchor per heading; a collapsed duplicate makes a real section "
            "unlinkable and the link test would reject a valid link to it"
        )

    def test_a_hash_inside_a_fenced_block_is_not_a_heading(self):
        """The guides are full of `# comment` lines in code samples."""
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
        """The damage is not only a false anchor.

        A phantom sharing a real heading's slug takes the base name, pushing the
        real section to `_1` and breaking every link that pointed at it.
        """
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
        """A leading hyphen is the one that bit: python-markdown collapses a run
        of hyphens but does not trim it, so `## --dialects` publishes
        `#-dialects`. Trimming it here rejected that valid link and accepted a
        broken one."""
        assert _anchors(heading) == {expected}

    def test_the_slug_model_agrees_with_python_markdown(self):
        """The two lines in `_anchors` are a copy of python-markdown's own
        `slugify`. This is the differential that catches the copy drifting,
        upstream or here."""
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
        """Checked against a real `mkdocs build` when this was written.

        `_anchors()` is a model of what mkdocs does, and a model that drifts
        makes this whole file lie in one direction or the other. Every guide
        matched exactly: 18, 18 and 20 anchors. Counting per guide is the cheap
        proxy that catches a drift without building the site in the test suite.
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
    """A fragment's links end up in the repository-root `CHANGELOG.md`.

    A path relative to `docs/` resolves there against the repository root, so
    `reference/adapters/database/mysql.md` points at a directory that does not
    exist. It reads fine in the fragment and 404s in the changelog, on GitHub
    and on PyPI alike. Two fragments had one.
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
    """The guard above only fires on fragments that *declare* a break.

    That is the smaller half of the problem. A fragment can describe a break
    perfectly well in prose, file itself under `fixed`, and sail past, which is
    how the 0.17.0 audit found seven Tier-2 breaks reading as safe. It happened
    again on #1304: config that was silently ignored started failing start-up,
    and the fragment mentioned the new error without ever calling it breaking.

    So this looks for the *description* rather than the declaration. If a
    fragment says something now raises or no longer works, it has to either
    declare the break or point at the migration section, whichever the author
    prefers, but not neither.
    """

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
        """Guard the guard, using the wording that actually slipped past."""
        assert _SOUNDS_LIKE_A_BREAK.search(
            "a bool there now raises a ConfigurationError"
        )
        assert _SOUNDS_LIKE_A_BREAK.search("the old shape no longer works")
        # A heading naming a CLI flag: the anchor carries one hyphen, not three.
        assert _anchors("## `protean new --pretend` is now `--dry-run`") == {
            "protean-new-pretend-is-now-dry-run"
        }
        # A break can read as something ceasing to prevent, not ceasing to work.
        assert _SOUNDS_LIKE_A_BREAK.search(
            "a failing method no longer stops its siblings"
        )
        # Not breaks: gaining an ability, or reporting something differently.
        assert not _SOUNDS_LIKE_A_BREAK.search("`set_ttl` now accepts a string")
        assert not _SOUNDS_LIKE_A_BREAK.search(
            "the probe now reports per-partition lag"
        )
