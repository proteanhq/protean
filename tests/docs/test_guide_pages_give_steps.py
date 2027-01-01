"""A guide page in ``PAGES`` gives steps, and links the pages that explain and list.

The text before a page's first H2 links the concept page for the reasons. Each
H2 and H3 names a task, so it is never the title of an explanation or the name
of one option.
"""

from __future__ import annotations

import re

import pytest

from tests.docs.support import DOCS

pytestmark = pytest.mark.no_test_domain

# Each guide page, with the concept page its opener links.
PAGES = {
    "guides/change-state/application-services.md": "concepts/building-blocks/application-services.md",
    "guides/change-state/command-handlers.md": "concepts/building-blocks/command-handlers.md",
    "guides/change-state/commands.md": "concepts/building-blocks/commands.md",
    "guides/change-state/repositories.md": "concepts/building-blocks/repositories.md",
    "guides/change-state/retrieve-aggregates.md": "concepts/building-blocks/repositories.md",
    "guides/change-state/snapshots.md": "concepts/architecture/event-sourcing.md",
    "guides/change-state/temporal-queries.md": "concepts/architecture/event-sourcing.md",
    "guides/change-state/unit-of-work.md": "concepts/foundations/changing-state.md",
    "guides/compose-a-domain/choosing-adapters.md": "concepts/ports-and-adapters/index.md",
    "guides/compose-a-domain/when-to-compose.md": "concepts/ports-and-adapters/index.md",
    "guides/consume-state/cloudevents.md": "concepts/building-blocks/events.md",
    "guides/consume-state/event-handlers.md": "concepts/building-blocks/event-handlers.md",
    "guides/consume-state/event-upcasting.md": "concepts/building-blocks/events.md",
    "guides/consume-state/process-managers.md": "concepts/building-blocks/process-managers.md",
    "guides/consume-state/projections.md": "concepts/building-blocks/projections.md",
    "guides/consume-state/projectors.md": "concepts/building-blocks/projectors.md",
    "guides/consume-state/query-handlers.md": "concepts/building-blocks/query-handlers.md",
    "guides/consume-state/subscribers.md": "concepts/building-blocks/subscribers.md",
    "guides/domain-behavior/aggregate-mutation.md": "concepts/building-blocks/aggregates.md",
    "guides/domain-behavior/domain-services.md": "concepts/building-blocks/domain-services.md",
    "guides/domain-behavior/invariants.md": "concepts/foundations/invariants.md",
    "guides/domain-behavior/message-enrichment.md": "concepts/building-blocks/events.md",
    "guides/domain-behavior/raising-events.md": "concepts/building-blocks/events.md",
    "guides/domain-behavior/status-transitions.md": "concepts/building-blocks/aggregates.md",
    "guides/domain-behavior/validations.md": "concepts/philosophy/always-valid.md",
    "guides/domain-definition/aggregates.md": "concepts/building-blocks/aggregates.md",
    "guides/domain-definition/entities.md": "concepts/building-blocks/entities.md",
    "guides/domain-definition/events.md": "concepts/building-blocks/events.md",
    "guides/domain-definition/relationships.md": "concepts/building-blocks/aggregates.md",
    "guides/domain-definition/value-objects.md": "concepts/building-blocks/value-objects.md",
}

CONCEPTS = DOCS / "concepts"

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_ANCHOR = re.compile(r"\s*\{[^}]*\}$")
_LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)\s]*)?\)")
_CODE_SPAN = re.compile(r"`[^`]+`")
_EXPLANATION_START = re.compile(r"(How|Why|When) |The Problem\b")
_EXPLANATION_PART = re.compile(
    r" vs\b|Workflow|Structure$|^((The|Using the) )?`@\w+(\([^`]*\))?` [Dd]ecorators?$"
)


def lines_outside_fences(text: str) -> list[str]:
    """Return the lines of ``text`` that no code fence holds."""
    lines = []
    fence = ""
    for line in text.splitlines():
        match = _FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
        elif match:
            fence = match[1]
        else:
            lines.append(line)
    return lines


def headings(text: str) -> list[tuple[int, str]]:
    """Return the level and title of each H2 and H3, without a trailing anchor."""
    return [
        (len(match[1]), _ANCHOR.sub("", match[2]))
        for line in lines_outside_fences(text)
        if (match := _HEADING.match(line))
    ]


def opener_concept_links(page: str, text: str) -> list[str]:
    """Return the ``docs/concepts/`` pages linked before the first H2, relative to ``docs/``."""
    opener = []
    for line in lines_outside_fences(text):
        if line.startswith("## "):
            break
        opener.append(line)
    folder = (DOCS / page).parent
    return [
        path.relative_to(DOCS).as_posix()
        for target in _LINK.findall("\n".join(opener))
        if (path := (folder / target).resolve()).is_file()
        and path.is_relative_to(CONCEPTS)
    ]


def explanation_headings(text: str) -> list[str]:
    return [
        title
        for _, title in headings(text)
        if _EXPLANATION_START.match(title) or _EXPLANATION_PART.search(title)
    ]


def option_headings(text: str) -> list[str]:
    return [
        title
        for level, title in headings(text)
        if level == 3 and _CODE_SPAN.fullmatch(title)
    ]


@pytest.mark.parametrize("page", PAGES)
def test_the_opener_links_the_concept_page(page: str):
    text = (DOCS / page).read_text(encoding="utf-8")

    assert PAGES[page] in opener_concept_links(page, text), (
        f"{page} does not link {PAGES[page]} before its first H2"
    )


@pytest.mark.parametrize("page", PAGES)
def test_no_heading_titles_an_explanation(page: str):
    text = (DOCS / page).read_text(encoding="utf-8")

    assert headings(text), f"{page} has no H2 or H3"
    assert explanation_headings(text) == []


@pytest.mark.parametrize("page", PAGES)
def test_no_h3_is_only_an_option_name(page: str):
    text = (DOCS / page).read_text(encoding="utf-8")

    assert headings(text), f"{page} has no H2 or H3"
    assert option_headings(text) == []


@pytest.mark.parametrize(
    "line",
    [
        "### How it works",
        "## Why aggregates",
        "## The Problem",
        "## Synchronous vs Asynchronous Processing",
        "### Field Validators vs. Invariants",
        "### Event Processing Workflows",
        "### How it works {#how-it-works}",
        "## When Invariants Run",
        "## Error Structure",
        "## `@invariant` decorator",
        "## The `@use_case` Decorator",
        "## Using the `@use_case` decorator",
        "## The `@handle(X)` decorator",
        "## The `@handle` decorators",
    ],
)
def test_an_explanation_title_is_refused(line: str):
    assert len(explanation_headings(line)) == 1


@pytest.mark.parametrize(
    "line",
    [
        "### `abstract`",
        "### `limit` {#limit}",
        "### `limit` { #limit }",
    ],
)
def test_an_option_name_is_refused(line: str):
    assert len(option_headings(line)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "### Set the `limit`",
        "### `limit` and `database`",
        "## Show the parent",
        "## Mark a use case with `@use_case`",
        "```markdown\n## How it works\n### `abstract`\n```",
        "````markdown\n```\n## How it works\n```\n### `abstract`\n````",
    ],
)
def test_a_task_title_and_a_fenced_line_are_accepted(text: str):
    assert explanation_headings(text) == []
    assert option_headings(text) == []


def test_a_heading_after_a_fence_is_still_read():
    text = "```python\n# code\n```\n\n## How it works\n"

    assert explanation_headings(text) == ["How it works"]


@pytest.mark.parametrize(
    ("text", "links"),
    [
        pytest.param(
            "See [Events](../../concepts/building-blocks/events.md#facts).\n\n## Define",
            ["concepts/building-blocks/events.md"],
            id="concept-link",
        ),
        pytest.param("Define an event.\n\n## Define", [], id="no-link"),
        pytest.param(
            "See [Fields](fields.md).\n\n## Define", [], id="link-to-another-guide"
        ),
        pytest.param(
            "See [Gone](../../concepts/building-blocks/gone.md).\n\n## Define",
            [],
            id="missing-file",
        ),
        pytest.param(
            "Define an event.\n\n## Define\n\n"
            "See [Events](../../concepts/building-blocks/events.md).",
            [],
            id="link-after-the-first-h2",
        ),
    ],
)
def test_only_a_concept_link_before_the_first_h2_counts(text: str, links: list[str]):
    assert opener_concept_links("guides/domain-definition/events.md", text) == links
