"""Check that no page shows an event handler subscribed to another aggregate's stream.

``check`` reports ``EVENT_HANDLER_FOREIGN_EVENT`` for an event handler of an
event owned by exactly one other aggregate. It skips an event with no owning
aggregate and an event defined by more than one aggregate. On a page, such a
handler sets ``stream_category`` to another aggregate's stream. Each page puts
the handler on the event's owning aggregate. That handler issues a command.

A code block may still set ``stream_category`` on an event handler in two cases:

- a ``$any`` handler, which reacts to every event on a stream on purpose.
- the anti-pattern itself, when the block or the text before it names
  ``EVENT_HANDLER_FOREIGN_EVENT``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from protean import dx
from tests.support.snippets import expand_includes

pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
REPO_ROOT = Path(__file__).resolve().parents[2]

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the pages are read by path",
        allow_module_level=True,
    )

# The folders an include path is relative to, as in mkdocs.yml.
SNIPPET_BASES = (REPO_ROOT / "docs_src", REPO_ROOT / "examples")

SKILLS = ("event-handler", "add-event", "add-use-case", "refactor-introduce-events")
GUIDE = REPO_ROOT / "docs" / "guides" / "consume-state" / "event-handlers.md"
DOCS_PAGES = tuple(
    REPO_ROOT / "docs" / page
    for page in (
        "concepts/async-processing/stream-categories.md",
        "concepts/async-processing/subscriptions.md",
        "patterns/calling-external-systems-from-handlers.md",
        "patterns/connect-concepts-across-domains.md",
    )
)

FENCE = re.compile(r"^([ \t]*)```[^\n]*\n(.*?)^\1```", re.MULTILINE | re.DOTALL)
# Matches the decorator form and the class form, ``class X(EventHandler, ...):``.
EVENT_HANDLER = re.compile(
    r"(?:event_handler\(|\(EventHandler,)(.*?)\):?[ \t]*(?:#[^\n]*)?\n", re.DOTALL
)
HANDLE = re.compile(r"@handle\((.*?)\)")
CODE = "EVENT_HANDLER_FOREIGN_EVENT"
# The number of characters before a block that may carry its anti-pattern label.
LABEL_WINDOW = 400


def _pages() -> list[Path]:
    pages = [
        page
        for skill in SKILLS
        for page in sorted((PACK_ROOT / dx.SKILLS_DIR / skill).rglob("*.md"))
    ]
    pages += sorted((PACK_ROOT / "rules").glob("*.md"))
    pages += [page for page in (GUIDE, *DOCS_PAGES) if page.is_file()]
    return pages


def _read(page: Path) -> str:
    """Return the page text with its ``--8<--`` includes expanded, as the docs show it."""
    return expand_includes(page.read_text(), SNIPPET_BASES)


def _unlabelled_foreign_handlers(text: str) -> list[int]:
    """Return the line numbers of code blocks that show a foreign handler with no label."""
    lines = []
    previous_end = 0
    for block in FENCE.finditer(text):
        code = block.group(2)
        # The label must sit between this block and the one before it.
        start = max(previous_end, block.start() - LABEL_WINDOW)
        before = text[start : block.start()]
        previous_end = block.end()
        if CODE in code or CODE in before:
            continue
        handlers = list(EVENT_HANDLER.finditer(code))
        for index, handler in enumerate(handlers):
            end = handlers[index + 1].start() if index + 1 < len(handlers) else None
            if "stream_category" in handler.group(1) and not _wildcard_only(
                code[handler.end() : end]
            ):
                lines.append(text.count("\n", 0, block.start()) + 1)
                break
    return lines


def _wildcard_only(body: str) -> bool:
    targets = HANDLE.findall(body)
    return bool(targets) and all(target == '"$any"' for target in targets)


def test_no_page_shows_an_unlabelled_foreign_handler() -> None:
    pages = _pages()
    assert pages, "the pack must ship the pages this test reads"

    found = {
        str(page): lines
        for page in pages
        if (lines := _unlabelled_foreign_handlers(_read(page)))
    }
    assert found == {}


def test_the_scan_finds_an_unlabelled_foreign_handler() -> None:
    page = (
        "Sync the stock:\n\n"
        "```python\n"
        "@domain.event_handler(\n"
        "    part_of=Inventory, stream_category=Order.meta_.stream_category\n"
        ")\n"
        "class OrderEventsHandler:\n"
        "    @handle(OrderShipped)\n"
        "    def on_shipped(self, event): ...\n"
        "```\n"
    )
    assert _unlabelled_foreign_handlers(page) == [3]


def test_the_scan_accepts_a_labelled_anti_pattern_and_an_any_handler() -> None:
    page = (
        f"Wrong: `check` reports this as `{CODE}`.\n\n"
        "```python\n"
        "@domain.event_handler(part_of=Inventory, stream_category='order')\n"
        "class OrderEventsHandler: ...\n"
        "```\n\n"
        "```python\n"
        "@domain.event_handler(part_of=AuditLog, stream_category='task')\n"
        "class TaskAuditor:\n"
        '    @handle("$any")\n'
        "    def on_any(self, event): ...\n"
        "```\n"
    )
    assert _unlabelled_foreign_handlers(page) == []


def test_a_label_does_not_carry_over_to_the_next_block() -> None:
    page = (
        f"Wrong: `check` reports this as `{CODE}`.\n\n"
        "```python\n"
        "@domain.event_handler(part_of=Inventory, stream_category='order')\n"
        "class OrderEventsHandler: ...\n"
        "```\n\n"
        "```python\n"
        "@domain.event_handler(part_of=Billing, stream_category='order')\n"
        "class OrderBilling:\n"
        "    @handle(OrderPlaced)\n"
        "    def on_placed(self, event): ...\n"
        "```\n"
    )
    assert _unlabelled_foreign_handlers(page) == [8]


def test_the_scan_finds_a_foreign_event_beside_an_any_handler() -> None:
    page = (
        "```python\n"
        "@domain.event_handler(part_of=AuditLog, stream_category='task')\n"
        "class TaskAuditor:\n"
        "    @handle(TaskCreated)\n"
        "    def on_created(self, event): ...\n"
        "\n"
        '    @handle("$any")\n'
        "    def on_any(self, event): ...\n"
        "```\n"
    )
    assert _unlabelled_foreign_handlers(page) == [1]


def test_the_scan_finds_a_foreign_handler_after_an_any_handler() -> None:
    page = (
        "```python\n"
        "@domain.event_handler(part_of=AuditLog, stream_category='task')\n"
        "class TaskAuditor:\n"
        '    @handle("$any")\n'
        "    def on_any(self, event): ...\n"
        "\n"
        "@domain.event_handler(part_of=Inventory, stream_category='order')\n"
        "class OrderEventsHandler:\n"
        "    @handle(OrderShipped)\n"
        "    def on_shipped(self, event): ...\n"
        "```\n"
    )
    assert _unlabelled_foreign_handlers(page) == [1]


HAND_OFF_LINK = "guides/consume-state/event-handlers.md#defining-an-event-handler"


@pytest.mark.parametrize("page", DOCS_PAGES[:2], ids=lambda page: page.name)
def test_the_stream_category_pages_keep_the_explanation_and_point_to_the_hand_off(
    page: Path,
) -> None:
    text = _read(page)
    any_handlers = [
        handler
        for block in FENCE.finditer(text)
        for handlers in [list(EVENT_HANDLER.finditer(block.group(2)))]
        for index, handler in enumerate(handlers)
        if "stream_category" in handler.group(1)
        and _wildcard_only(
            block.group(2)[
                handler.end() : handlers[index + 1].start()
                if index + 1 < len(handlers)
                else None
            ]
        )
    ]
    assert any_handlers, f"{page.name} must still show a $any stream_category handler"
    assert HAND_OFF_LINK in text, f"{page.name} must link to the command hand-off"
