"""Collect and write the import changes of the rewrite passes."""

from __future__ import annotations

import ast
import io
import sys
import tokenize
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from protean.upgrade_rewrite.scope import FUNCTIONS, Scope, _imported_paths, last_name
from protean.upgrade_rewrite.source import Edit, SourceFile

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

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
FIELD_ALIAS = "EmbeddedValueObject"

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
    # The modules that a plain ``import`` statement no longer needs to import.
    dropped: dict[ast.Import, set[Alias]] = field(default_factory=dict)

    def require(self, module: str, name: str, asname: str | None = None) -> None:
        """Add ``name`` to a ``from`` import unless another pass already added it."""
        alias = (name, asname)
        aliases = self.add.setdefault(module, [])
        if alias not in aliases:
            aliases.append(alias)

    def discard(self, module: str, name: str) -> None:
        """Remove ``name`` from a ``from`` import."""
        self.remove.setdefault(module, set()).add(name)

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
        self.dropped.update(other.dropped)

    def bindings(self) -> Iterator[tuple[str, str]]:
        """Yield the local name of each added import, with the path it stands for."""
        for module, aliases in self.add.items():
            for name, asname in aliases:
                yield asname or name, f"{module}.{name}"
        for module in self.plain:
            root = module.split(".")[0]
            yield root, root
        yield from ((local, module) for module, local in self.aliased.items())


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


def first_uses(
    source: SourceFile, edits: Iterable[Edit], *, new: bool = False
) -> dict[str, int]:
    """Return the first place where the module can read each name that ``edits`` write.

    A name in a function body counts too, because the module can call the function
    while Python imports it. With ``new``, a name that the replaced code reads at the
    same place is left out.
    """
    loads = _loads(source) if new else []
    uses: dict[str, int] = {}
    for edit in edits:
        names = _names_in(edit.text)
        names -= {name for name, at in loads if edit.start <= at < edit.end}
        for name in names:
            uses[name] = min(edit.start, uses.get(name, edit.start))
    return uses


def _names_in(text: str) -> set[str]:
    """Return each name in the code of ``text`` that does not follow a dot."""
    names: set[str] = set()
    before = ""
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.NAME and before != ".":
                names.add(token.string)
            before = token.string
    except (tokenize.TokenError, IndentationError):
        # The text of an edit can be part of a statement. Its tokens come first.
        pass
    return names


def _loads(source: SourceFile) -> list[tuple[str, int]]:
    """Return each name that the module reads outside a lambda, with its place."""
    found: list[tuple[str, int]] = []
    waiting: list[ast.AST] = [source.tree]
    while waiting:
        node = waiting.pop()
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            found.append((node.id, source.start(node)))
        if isinstance(node, ast.Lambda):
            # Only the defaults run with the statement.
            waiting.append(node.args)
        else:
            waiting.extend(ast.iter_child_nodes(node))
    return found


def require_late_imports(
    source: SourceFile, scope: Scope, edits: list[Edit], changes: ImportChanges
) -> None:
    """Add the top-level imports that ``edits`` rely on and that the module runs only after the first use, or never.

    The import of a name is added only when every binding of the name is a top-level
    import, or an import under ``if TYPE_CHECKING:``, of one path in ``protean`` or
    the standard library. An earlier import of a project module can form a cycle.
    """
    for name, place in first_uses(source, edits, new=True).items():
        statements = scope.bindings(name, source.tree)
        typing_only = [each for each in statements if _type_checking(source, each)]
        running = [each for each in statements if each not in typing_only]
        if not statements or (running and source.start(running[0]) < place):
            continue
        paths = {_imported_paths(statement).get(name) for statement in statements}
        path = paths.pop()
        top = all(source.parents.get(each) is source.tree for each in running)
        if paths or path is None or not top or not _outside_project(path):
            continue
        if isinstance(statements[0], ast.ImportFrom):
            module, _, imported = path.rpartition(".")
            changes.require(module, imported, name if name != imported else None)
        elif name == path:
            changes.plain.add(path)
        else:
            changes.aliased[path] = name


def _type_checking(source: SourceFile, statement: ast.stmt) -> bool:
    """Return whether ``statement`` is in the body of a top-level ``if TYPE_CHECKING:``."""
    block = source.parents.get(statement)
    return (
        isinstance(block, ast.If)
        and source.parents.get(block) is source.tree
        and last_name(block.test) == "TYPE_CHECKING"
        and statement in block.body
    )


def _outside_project(module: str) -> bool:
    root = module.split(".")[0]
    return root == "protean" or root in sys.stdlib_module_names


def import_edits(
    source: SourceFile, changes: ImportChanges, uses: Mapping[str, int] | None = None
) -> list[Edit]:
    """Return the edits that change or delete imports and add new ones.

    ``uses`` holds where the rewritten module first reads a name. An import from
    ``protean`` or the standard library then runs before that place.
    """
    uses = uses or {}
    end = len(source.text) + 1
    edits: list[Edit] = []
    new = _new_module_imports(source, changes, uses, end)
    project: list[str] = []
    deleted: list[ast.Import | ast.ImportFrom] = []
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
        # An earlier import of a project module can form a cycle.
        places = uses if _outside_project(module) else {}
        added = changes.add.get(module, [])
        late = [
            alias
            for alias in added
            if not writable
            or source.start(writable[0]) >= _first_use([alias], places, end)
        ]
        texts = _new_from(source, module, late, changes)
        if module in changes.project:
            project.extend(texts)
        else:
            new.extend((text, _first_use(late, places, end)) for text in texts)
        if writable:
            early = [alias for alias in added if alias not in late]
            edits.extend(
                _merge_from(source, module, writable, early, changes, places, deleted)
            )
    for statement, unused in changes.dropped.items():
        edits.extend(_drop_modules(source, statement, unused, deleted))
    edits.extend(_delete_run(source, run) for run in _runs_on_a_line(source, deleted))
    # ``_merge_from`` drops the unused names of the statements that it writes.
    edits.extend(
        _drop_unused(source, statement, names)
        for statement, names in changes.unused.items()
        if _module_of(statement) not in modules
    )
    standard = [each for each in new if _standard_text(each[0])]
    other = [each for each in new if not _standard_text(each[0])]
    edits.extend(_standard_import_edits(source, standard))
    if other:
        text = source.newline.join(text for text, _ in other)
        edits.append(insert_import(source, text, min(place for _, place in other)))
    if project:
        edits.append(_insert_project_imports(source, project))
    return edits


def _new_module_imports(
    source: SourceFile, changes: ImportChanges, uses: Mapping[str, int], end: int
) -> list[tuple[str, int]]:
    """Return each ``import <module>`` line that the module lacks before its first use, with that place."""
    new: list[tuple[str, int]] = []
    for module in sorted(changes.plain):
        place = uses.get(module.split(".")[0], end)
        if not any(
            isinstance(statement, ast.Import)
            and any(
                alias.name == module and alias.asname in {None, module}
                for alias in statement.names
            )
            for statement in _imports_before(source, place)
        ):
            new.append((f"import {module}", place))
    new.extend(
        (f"import {module} as {name}", uses.get(name, end))
        for module, name in sorted(changes.aliased.items())
    )
    return new


def _first_use(aliases: list[Alias], uses: Mapping[str, int], end: int) -> int:
    """Return the first place that reads one of ``aliases``, or ``end``."""
    return min((uses.get(asname or name, end) for name, asname in aliases), default=end)


def _new_from(
    source: SourceFile, module: str, added: list[Alias], changes: ImportChanges
) -> list[str]:
    """Return the ``from`` import that adds ``added``, or nothing when it needs none."""
    aliases = [
        alias
        for alias in added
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
    added_names: list[Alias],
    changes: ImportChanges,
    places: Mapping[str, int],
    deleted: list[ast.Import | ast.ImportFrom],
) -> Iterable[Edit]:
    """Yield the edits that drop names from ``statements`` and add ``added_names`` to one that runs before their first use.

    A statement with no kept or added name to write gets no edit, and joins ``deleted``.
    """
    removed = changes.remove.get(module, set())
    place = _first_use(added_names, places, len(source.text) + 1)
    early = [each for each in statements if source.start(each) < place]
    existing = [alias for statement in early for alias in _aliases(statement)]
    additions = [alias for alias in added_names if alias not in existing]
    target = _merge_target(early)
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
            deleted.append(statement)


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


def _drop_modules(
    source: SourceFile,
    statement: ast.Import,
    unused: set[Alias],
    deleted: list[ast.Import | ast.ImportFrom],
) -> Iterable[Edit]:
    """Yield the edit that removes each of ``unused`` from ``statement``.

    A statement that keeps no module gets no edit, and joins ``deleted``.
    """
    aliases = [(alias.name, alias.asname) for alias in statement.names]
    kept = [alias for alias in aliases if alias not in unused]
    if kept:
        names = ", ".join(map(alias_text, kept))
        yield Edit(source.start(statement), source.end(statement), f"import {names}")
    else:
        deleted.append(statement)


def _runs_on_a_line(
    source: SourceFile, statements: list[ast.Import | ast.ImportFrom]
) -> list[list[ast.Import | ast.ImportFrom]]:
    """Group the module-level ``statements`` that follow one another on a shared line."""
    runs: list[list[ast.Import | ast.ImportFrom]] = []
    above: ast.stmt | None = None
    for statement in source.tree.body:
        if (
            isinstance(statement, (ast.Import, ast.ImportFrom))
            and statement in statements
        ):
            previous = runs[-1][-1] if runs else None
            if (
                previous is not None
                and previous is above
                and previous.end_lineno == statement.lineno
            ):
                runs[-1].append(statement)
            else:
                runs.append([statement])
        above = statement
    return runs


def _delete_run(source: SourceFile, run: list[ast.Import | ast.ImportFrom]) -> Edit:
    """Return the edit that deletes the imports of ``run``, which share their lines."""
    first, last = run[0], run[-1]
    start, end = source.start(first), source.end(last)
    last_line = last.end_lineno or last.lineno
    # Another statement on the same line stays: drop the imports and one `;`.
    before = source.text[source.line_start(first.lineno) : start]
    after = source.text[end : source.line_start(last_line + 1)]
    rest = after.lstrip(" \t")[1:].lstrip(" \t")
    if after.lstrip(" \t").startswith(";") and rest.strip() and rest[0] != "#":
        return Edit(start, end + len(after) - len(rest), "")
    if before.strip():
        return Edit(start - len(before) + len(before.rstrip(" \t;")), end, "")
    return source.delete_lines(first.lineno, last_line)


def _standard_import_edits(
    source: SourceFile, imports: list[tuple[str, int]]
) -> list[Edit]:
    """Place each new standard-library import in isort order within its group, before its first use."""
    placements: dict[tuple[int, bool], list[str]] = {}
    for text, place in imports:
        statements = _imports_before(source, place)
        standard = [
            statement for statement in statements if _sorts_before_protean(statement)
        ]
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
            source.newline.join(texts) + source.newline,
            opens_group=boundary,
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


def _imports_before(
    source: SourceFile, place: int
) -> list[ast.Import | ast.ImportFrom]:
    """Return the top-level imports that start before ``place``."""
    return [
        statement
        for statement in source.tree.body
        if isinstance(statement, (ast.Import, ast.ImportFrom))
        and source.start(statement) < place
    ]


def insert_import(source: SourceFile, text: str, place: int | None = None) -> Edit:
    """Insert ``text`` at the module's top-level import position, above ``place`` when given."""
    body = source.tree.body
    imports = _imports_before(source, len(source.text) + 1 if place is None else place)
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
