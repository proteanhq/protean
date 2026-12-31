"""Pages teach the class form, apart from the old-form lines a reader upgrades from."""

import re

from hooks.migration_guide import assemble
from tests.docs.support import DOCS

# Pages that keep the old forms as written: ADRs, the released migration
# guides, the changelog and the forms `protean upgrade` rewrites.
EXCLUDED = re.compile(
    r"^(adr/|changelog\.md$|guides/migration/v0-1[5-8]\.md$|"
    r"reference/cli/upgrade\.md$)"
)

_KINDS = (
    "aggregate|entity|value_object|command|event|query|projection|"
    "process_manager|command_handler|event_handler|query_handler|projector|"
    "domain_service|application_service|repository|database_model|"
    "subscriber|upcaster"
)
_BASES = (
    "Aggregate|Entity|ValueObject|Command|Event|Query|Projection|ProcessManager|"
    "CommandHandler|EventHandler|QueryHandler|Projector|DomainService|"
    "ApplicationService|Repository|EventSourcedRepository|DatabaseModel|"
    "Subscriber|Upcaster"
)
OLD_FORM = re.compile(
    rf"@[a-z_]+\.({_KINDS})\b"
    rf"|\bBase({_BASES})\b"
    r"|^\s*class Meta\b"
    r"|\.register\([A-Za-z_<>][A-Za-z0-9_.<>]*, *[a-z_]+="
)

# The section on the removal shows each removed form beside its error or its
# class statement.
KEPT_IN_THE_REMOVAL_SECTION = (
    (
        "| An element decorator, such as `@domain.aggregate`, or a call such as "
        "`domain.aggregate(Order)` | `AttributeError` |"
    ),
    (
        "| An option on `register()`, such as `domain.register(Order, "
        "event_sourced=True)` | `TypeError` |"
    ),
    (
        "| An import of a `Base*` name of an element kind, such as `BaseAggregate` | "
        "`ImportError` |"
    ),
    '@domain.aggregate(stream_category="orders")',
    "@domain.command(part_of=Order)",
    "class OrderCommandHandler(BaseCommandHandler):",
    "domain.register(OrderCommandHandler, part_of=Order)",
)

KEPT_LINES = {
    "guides/migration/v0-19.md": KEPT_IN_THE_REMOVAL_SECTION,
}


def _old_form_lines():
    found = []
    for page in sorted(DOCS.rglob("*.md")):
        relative = page.relative_to(DOCS).as_posix()
        if EXCLUDED.match(relative):
            continue
        for number, line in enumerate(assemble(page).splitlines(), start=1):
            if OLD_FORM.search(line):
                found.append((relative, number, line.strip()))
    return found


def test_only_the_kept_lines_show_the_old_forms():
    found = _old_form_lines()

    assert found
    by_page: dict[str, list[str]] = {}
    for page, _, line in found:
        by_page.setdefault(page, []).append(line)
    assert {page: sorted(lines) for page, lines in by_page.items()} == {
        page: sorted(lines) for page, lines in KEPT_LINES.items()
    }
