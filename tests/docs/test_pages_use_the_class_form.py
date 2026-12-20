"""Pages teach the class form, apart from the old-form lines a reader upgrades from."""

import re

from tests.docs.support import DOCS

# Pages that keep the old forms as written: ADRs, the released migration
# guides, the changelog and the forms `protean upgrade` rewrites.
EXCLUDED = re.compile(
    r"^(adr/|changelog\.md$|reference/migration/v0-1[5-8]\.md$|"
    r"reference/cli/upgrade\.md$)"
)

# The mypy message the type-checking page quotes names the class that defines
# ``__init_subclass__``.
KEPT_IN_TYPE_CHECKING = (
    'Unexpected keyword argument "stream_categroy" for "__init_subclass__" of '
    '"BaseAggregate"; did you mean "stream_category"?  [call-arg]'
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

# Each old-form line of v0-19.md, once per occurrence. Each line shows the 0.18
# code a reader upgrades from, describes it, or quotes a message Protean prints.
KEPT_IN_V0_19 = (
    "0.18 code that passes the old name to the `@domain.aggregate` decorator or to",
    "@domain.aggregate(is_event_sourced=True)",
    "# subclass `BaseEventSourcedRepository` and register the subclass with",
    "# `domain.register(<Repository>, part_of=Account)`.",
    "@domain.aggregate",
    "class Meta:",
    "`@domain.process_manager` alone. A process manager that subclasses",
    "`BaseProcessManager` got none. Protean set `id` to the correlation value when",
    "`@domain.process_manager(...)` and `domain.register(...)`.",
    "- **A `dao_for()` annotated with `type[BaseDatabaseModel]`.** mypy reports an",
    "- **A model whose `from_entity()` takes `entity: BaseEntity`.** mypy reports",
    '@domain.aggregate(provider="analytics")',
    '@domain.repository(part_of=Report, database="postgresql")',
    "registers. Before 0.19, `@domain.repository` checked the value against the",
    "`database=` or `provider=` on `@domain.entity` or in `domain.register()` for",
    '@domain.aggregate(provider="analytics")',
    '@domain.entity(part_of=Order, provider="analytics")',
    "class statement runs. `schema_name=` on `@domain.aggregate`, `@domain.entity`",
    "or `@domain.projection` raises when the decorator runs, and `schema_name=` in",
    "``Moved option(s): `schema_name` is now set on `@domain.database_model(part_of=Order)` ``",
    '@domain.aggregate(schema_name="orders")',
    "`@domain.database_model(part_of=Document)`.``. A portable `Index(...)` in a",
    "@domain.aggregate(",
    "@domain.aggregate",
    '@myproj.command(part_of="Order")',
    "as an `@domain.aggregate` decorator. It runs the readiness checks only when you",
)

KEPT_LINES = {
    "reference/migration/v0-19.md": KEPT_IN_V0_19,
    "reference/type-checking/index.md": (KEPT_IN_TYPE_CHECKING,),
}


def _old_form_lines():
    found = []
    for page in sorted(DOCS.rglob("*.md")):
        relative = page.relative_to(DOCS).as_posix()
        if EXCLUDED.match(relative):
            continue
        for number, line in enumerate(page.read_text().splitlines(), start=1):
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
