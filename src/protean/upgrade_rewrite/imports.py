"""Write ``from ... import ...`` statements for the rewrite."""

from __future__ import annotations

# Each removed ``Base*`` name, with the name ``protean`` exports for it.
BASE_NAMES = {
    "BaseAggregate": "Aggregate",
    "BaseApplicationService": "ApplicationService",
    "BaseCommand": "Command",
    "BaseCommandHandler": "CommandHandler",
    "BaseDatabaseModel": "DatabaseModel",
    "BaseDomainService": "DomainService",
    "BaseEntity": "Entity",
    "BaseEvent": "Event",
    "BaseEventHandler": "EventHandler",
    "BaseEventSourcedRepository": "EventSourcedRepository",
    "BaseProcessManager": "ProcessManager",
    "BaseProjection": "Projection",
    "BaseProjector": "Projector",
    "BaseQuery": "Query",
    "BaseQueryHandler": "QueryHandler",
    "BaseRepository": "Repository",
    "BaseSubscriber": "Subscriber",
    "BaseUpcaster": "Upcaster",
    "BaseValueObject": "ValueObject",
}

# The modules that export the ``ValueObject`` field.
FIELD_MODULES = ("protean.fields", "protean.fields.embedded")
FIELD_ALIAS = "ValueObjectField"

LINE_LIMIT = 88

Alias = tuple[str, str | None]


def alias_text(alias: Alias) -> str:
    """Return the import text for ``alias``, with ``as`` when it renames."""
    name, asname = alias
    return f"{name} as {asname}" if asname and asname != name else name


def _sort_key(alias: Alias) -> tuple[int, str]:
    """Order names as isort's ``order-by-type`` does: constants, classes, then the rest."""
    name = alias[0]
    if name.isupper() and len(name) > 1:
        rank = 0
    elif name[:1].isupper():
        rank = 1
    else:
        rank = 2
    return rank, name


def merge(existing: list[Alias], added: list[Alias]) -> list[Alias]:
    """Return ``existing`` and ``added`` without repeats, sorted."""
    names = list(dict.fromkeys([*existing, *added]))
    return sorted(names, key=_sort_key)


def render_from(
    module: str, aliases: list[Alias], indent: str = "", newline: str = "\n"
) -> str:
    """Return ``from <module> import ...``, in parentheses when one line is too long."""
    texts = [alias_text(a) for a in aliases]
    line = f"from {module} import {', '.join(texts)}"
    if len(indent) + len(line) <= LINE_LIMIT:
        return line
    inner = "".join(f"{indent}    {text},{newline}" for text in texts)
    return f"from {module} import ({newline}{inner}{indent})"
