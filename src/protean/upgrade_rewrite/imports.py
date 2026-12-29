"""Collect and write the import changes of the rewrite passes."""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from protean.upgrade_rewrite.scope import FUNCTIONS
from protean.upgrade_rewrite.source import Edit, SourceFile

if TYPE_CHECKING:
    from collections.abc import Iterable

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
FIELD_MODULES = (
    "protean.fields",
    "protean.fields.basic",
    "protean.fields.embedded",
)
FIELD_ALIAS = "ValueObjectField"

LINE_LIMIT = 88

Alias = tuple[str, str | None]


@dataclass
class ImportChanges:
    """The names a pass adds and removes, keyed by their import module."""

    add: dict[str, list[Alias]] = field(default_factory=dict)
    remove: dict[str, set[str]] = field(default_factory=dict)
    plain: set[str] = field(default_factory=set)
    # The local name of each module that ``import <module> as <name>`` binds.
    aliased: dict[str, str] = field(default_factory=dict)
    # The modules of ``add`` that belong to the project.
    project: set[str] = field(default_factory=set)
    # The local names that a statement no longer needs to bind.
    unused: dict[ast.ImportFrom, set[str]] = field(default_factory=dict)

    def require(self, module: str, name: str, asname: str | None = None) -> None:
        """Add ``name`` to a ``from`` import unless another pass already added it."""
        alias = (name, asname)
        aliases = self.add.setdefault(module, [])
        if alias not in aliases:
            aliases.append(alias)

    def discard(self, module: str, name: str) -> None:
        """Remove ``name`` from a ``from`` import."""
        self.remove.setdefault(module, set()).add(name)

    def bound(self) -> dict[str, str]:
        """Return what each added import binds, by its local name."""
        names = {
            asname or name: f"{module}.{name}"
            for module, aliases in self.add.items()
            for name, asname in aliases
        }
        roots = {module.split(".")[0] for module in self.plain}
        renamed = {name: module for module, name in self.aliased.items()}
        return {**names, **renamed, **{root: root for root in roots}}

    def extend(self, other: ImportChanges) -> None:
        """Merge another pass's changes into these changes."""
        for module, aliases in other.add.items():
            for name, asname in aliases:
                self.require(module, name, asname)
        for module, names in other.remove.items():
            self.remove.setdefault(module, set()).update(names)
        self.plain.update(other.plain)
        self.aliased.update(other.aliased)
        self.project.update(other.project)
        for statement, names in other.unused.items():
            self.unused.setdefault(statement, set()).update(names)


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


def import_edits(source: SourceFile, changes: ImportChanges) -> list[Edit]:
    """Return one edit for each changed import, plus any new import block."""
    edits: list[Edit] = []
    new: list[str] = [
        f"import {module}"
        for module in sorted(changes.plain)
        if not any(
            isinstance(statement, ast.Import)
            and any(
                alias.name == module and alias.asname in {None, module}
                for alias in statement.names
            )
            for statement in source.tree.body
        )
    ]
    new.extend(
        f"import {module} as {name}" for module, name in sorted(changes.aliased.items())
    )
    project: list[str] = []
    modules = {*changes.add, *changes.remove}
    for module in sorted(modules):
        statements = [
            statement
            for statement in source.tree.body
            if isinstance(statement, ast.ImportFrom) and _module_of(statement) == module
        ]
        writable = [
            statement
            for statement in statements
            if all(alias.name != "*" for alias in statement.names)
        ]
        if not writable:
            block = project if module in changes.project else new
            block.extend(_new_from(source, module, changes))
            continue
        edits.extend(_merge_from(source, module, writable, changes))
    # ``_merge_from`` drops the unused names of the statements that it writes.
    edits.extend(
        _drop_unused(source, statement, names)
        for statement, names in changes.unused.items()
        if _module_of(statement) not in modules
    )
    standard = [text for text in new if _standard_text(text)]
    other = [text for text in new if not _standard_text(text)]
    edits.extend(_standard_import_edits(source, standard))
    if other:
        edits.append(insert_import(source, source.newline.join(other)))
    if project:
        edits.append(_insert_project_imports(source, project))
    return edits


def _new_from(source: SourceFile, module: str, changes: ImportChanges) -> list[str]:
    """Return the ``from`` import that ``module`` needs, or nothing when it needs none."""
    aliases = [
        alias
        for alias in changes.add.get(module, [])
        if alias[0] not in changes.remove.get(module, set()) or alias[1] is not None
    ]
    if not aliases:
        return []
    return [render_from(module, merge([], aliases), "", source.newline)]


def _insert_project_imports(source: SourceFile, imports: list[str]) -> Edit:
    """Insert ``imports`` after the first run of top-level imports."""
    last: ast.stmt | None = None
    for statement in source.tree.body:
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            last = statement
        elif last is not None:
            break
    newline = source.newline
    if last is None:
        return insert_import(source, newline.join(imports))
    text = newline.join(imports) + newline
    return insert_after(source, last.end_lineno or last.lineno, text)


def import_offset(source: SourceFile, module: str, name: str) -> int:
    """Return where the top-level import of ``name`` starts, or where ``import_edits`` would add one from ``module``."""
    tops = [s for s in source.tree.body if isinstance(s, (ast.Import, ast.ImportFrom))]
    bound = [s for s in tops if any((a.asname or a.name) == name for a in s.names)]
    if bound:
        return source.start(bound[0])
    writable = [
        statement
        for statement in tops
        if isinstance(statement, ast.ImportFrom)
        and statement.level == 0
        and statement.module == module
        and all(alias.name != "*" for alias in statement.names)
    ]
    if module == "protean" and writable:
        return source.start(_merge_target(writable))
    return insert_import(source, "").start


def _merge_target(statements: list[ast.ImportFrom]) -> ast.ImportFrom:
    """Return the import that gains each new name."""
    return next(
        (
            statement
            for statement in statements
            if any(alias.asname is None for alias in statement.names)
        ),
        statements[0],
    )


def _merge_from(
    source: SourceFile,
    module: str,
    statements: list[ast.ImportFrom],
    changes: ImportChanges,
) -> Iterable[Edit]:
    existing = [alias for statement in statements for alias in _aliases(statement)]
    removed = changes.remove.get(module, set())
    additions = [
        alias for alias in changes.add.get(module, []) if alias not in existing
    ]
    target = _merge_target(statements)
    for statement in statements:
        used = _used_aliases(statement, changes.unused.get(statement, set()))
        kept = [alias for alias in used if alias[0] not in removed]
        added = additions if statement is target else []
        separate = [alias for alias in added if _separate_alias(alias, removed)]
        aliases = merge(kept, [alias for alias in added if alias not in separate])
        original = _aliases(statement)
        if aliases == original and not separate:
            continue
        parts = []
        if aliases:
            parts.append(render_from(module, aliases, "", source.newline))
        parts.extend(
            render_from(module, [alias], "", source.newline) for alias in separate
        )
        if parts:
            yield Edit(
                source.start(statement),
                source.end(statement),
                source.newline.join(parts),
            )
        else:
            yield _delete_import(source, statement)


def _aliases(statement: ast.ImportFrom) -> list[Alias]:
    return [(alias.name, alias.asname) for alias in statement.names]


def _module_of(statement: ast.ImportFrom) -> str:
    """Return the module that ``statement`` names, with a dot for each level."""
    return "." * statement.level + (statement.module or "")


def _used_aliases(statement: ast.ImportFrom, unused: set[str]) -> list[Alias]:
    return [
        (name, asname)
        for name, asname in _aliases(statement)
        if (asname or name) not in unused
    ]


def _drop_unused(
    source: SourceFile, statement: ast.ImportFrom, names: set[str]
) -> Edit:
    """Return the edit that drops the local ``names`` from ``statement``."""
    span = source.start(statement), source.end(statement)
    kept = _used_aliases(statement, names)
    if kept:
        text = render_from(_module_of(statement), kept, "", source.newline)
        return Edit(*span, text)
    if not source.fills_lines(statement):
        return Edit(*span, "pass")
    return source.delete_lines(
        statement.lineno, statement.end_lineno or statement.lineno
    )


def _separate_alias(alias: Alias, removed: set[str]) -> bool:
    """Keep the field alias on its own line when it replaces the plain import."""
    return alias == ("ValueObject", FIELD_ALIAS) and alias[0] in removed


def _delete_import(source: SourceFile, statement: ast.ImportFrom) -> Edit:
    start, end = source.statement_lines(statement)
    # Another statement on the same line stays: drop the import and one `;`.
    before = source.text[start : source.start(statement)]
    after = source.text[source.end(statement) : end]
    rest = after.lstrip(" \t")[1:].lstrip(" \t")
    if after.lstrip(" \t").startswith(";") and rest.strip() and rest[0] != "#":
        cut = len(after) - len(rest)
        return Edit(source.start(statement), source.end(statement) + cut, "")
    if before.strip():
        return Edit(start + len(before.rstrip(" \t;")), source.end(statement), "")
    # Removing the only import before a class must not leave a blank first line.
    if start == 0:
        lineno = (statement.end_lineno or statement.lineno) + 1
        while not source.line(lineno).strip() and source.line(lineno):
            end = source.line_start(lineno + 1)
            lineno += 1
    return Edit(start, end, "")


def _standard_import_edits(source: SourceFile, imports: list[str]) -> list[Edit]:
    """Place new standard-library imports in isort order within their group."""
    placements: dict[tuple[int, bool], list[str]] = {}
    statements = [
        statement
        for statement in source.tree.body
        if isinstance(statement, (ast.Import, ast.ImportFrom))
    ]
    standard = [
        statement for statement in statements if _sorts_before_protean(statement)
    ]
    for text in imports:
        key = _import_sort_key(text)
        later = next(
            (
                statement
                for statement in standard
                if _statement_sort_key(statement) > key
            ),
            None,
        )
        boundary = False
        if later is not None:
            offset = source.line_start(later.lineno)
        elif standard:
            last = standard[-1]
            offset = source.line_start((last.end_lineno or last.lineno) + 1)
        else:
            later = next(
                (
                    statement
                    for statement in statements
                    if not _sorts_before_protean(statement)
                ),
                None,
            )
            if later is not None:
                offset = source.line_start(later.lineno)
            elif source.tree.body:
                first = source.tree.body[0]
                offset = source.line_start(first.lineno)
            else:
                offset = len(source.text)
            boundary = True
        placements.setdefault((offset, boundary), []).append(text)
    return [
        Edit(
            offset,
            offset,
            source.newline.join(texts) + source.newline * (2 if boundary else 1),
        )
        for (offset, boundary), texts in placements.items()
    ]


def _import_sort_key(text: str) -> tuple[int, str]:
    plain = text.startswith("import ")
    module = text.split()[1]
    return (0 if plain else 1), module


def _statement_sort_key(statement: ast.Import | ast.ImportFrom) -> tuple[int, str]:
    if isinstance(statement, ast.ImportFrom):
        if statement.module == "__future__":
            return -1, ""
        return 1, statement.module or ""
    return 0, statement.names[0].name


def _standard_text(text: str) -> bool:
    module = text.split()[1].split(".")[0]
    return module in sys.stdlib_module_names


def insert_import(source: SourceFile, text: str) -> Edit:
    """Insert ``text`` at the module's top-level import position."""
    body = source.tree.body
    imports = [s for s in body if isinstance(s, (ast.Import, ast.ImportFrom))]
    newline = source.newline
    later = [s for s in imports if not _sorts_before_protean(s)]
    if later:
        offset = source.line_start(later[0].lineno)
        return Edit(offset, offset, text + newline)
    if imports:
        return insert_after(
            source,
            imports[-1].end_lineno or imports[-1].lineno,
            newline + text + newline,
        )
    if body and _is_docstring(body[0]):
        return insert_after(
            source,
            body[0].end_lineno or body[0].lineno,
            newline + text + newline,
        )
    if body:
        first = body[0]
        lines = [
            first.lineno,
            *(d.lineno for d in getattr(first, "decorator_list", [])),
        ]
        offset = source.line_start(min(lines))
        blank = 2 if isinstance(first, (*FUNCTIONS[:2], ast.ClassDef)) else 1
        return Edit(offset, offset, text + newline * (1 + blank))
    return insert_after(source, len(source.text.splitlines()), text + newline)


def insert_after(source: SourceFile, lineno: int, text: str) -> Edit:
    """Insert ``text`` after ``lineno``, adding a missing final line break."""
    offset = source.line_start(lineno + 1)
    if (
        offset == len(source.text)
        and not source.text.endswith(("\n", "\r"))
        and source.text
    ):
        text = source.newline + text
    return Edit(offset, offset, text)


def _sorts_before_protean(statement: ast.Import | ast.ImportFrom) -> bool:
    """Return whether ``statement`` imports only ``__future__`` or standard library modules."""
    if isinstance(statement, ast.ImportFrom):
        if statement.level:
            return False
        names = [statement.module or ""]
    else:
        names = [alias.name for alias in statement.names]
    tops = {name.split(".")[0] for name in names}
    return all(top in sys.stdlib_module_names or top == "__future__" for top in tops)


def _is_docstring(statement: ast.stmt) -> bool:
    return (
        isinstance(statement, ast.Expr)
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
    )
