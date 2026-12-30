"""Find the statements that change the config of a domain after its ``Domain(...)`` call."""

from __future__ import annotations

import ast
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from protean.upgrade_rewrite.project import DomainInfo, Project
from protean.upgrade_rewrite.scope import (
    Calls,
    Scope,
    calls_by_function,
    dotted,
    passed_values,
)
from protean.upgrade_rewrite.source import SourceFile

_MUTATORS = {"clear", "pop", "popitem", "setdefault", "update"}
_READERS = {"get", "setdefault"}
# The keys from the config down to a provider: ``databases``, its name and ``provider``.
_PROVIDER_DEPTH = 3


@dataclass(frozen=True)
class ConfigWrite:
    """A statement that changes the config of ``info``."""

    info: DomainInfo
    source: SourceFile
    line: int
    # The keys from the config down to the changed value. ``None`` for a key that is
    # not a string literal.
    keys: tuple[str | None, ...]
    # The new value, or ``None`` for one the source does not settle.
    value: ast.expr | None
    # The value joins the keys that are already there.
    merges: bool = False

    @property
    def place(self) -> str:
        """Return the file and line of the statement."""
        return f"{self.source.path.name}:{self.line}"

    def changes(self, path: Sequence[str], current: str) -> bool:
        """Return whether the setting at the keys of ``path`` can differ from ``current`` afterwards."""
        if any(
            key not in (None, step) for key, step in zip(self.keys, path, strict=False)
        ):
            return False
        if len(self.keys) > len(path):
            return False
        value, merges = self.value, self.merges
        for step in path[len(self.keys) :]:
            if not isinstance(value, ast.Dict):
                return True
            names = [
                key.value if isinstance(key, ast.Constant) else None
                for key in value.keys
            ]
            if None in names:
                return True
            if step not in names:
                return not merges
            # Python keeps the last value of a repeated key.
            last = len(names) - 1 - names[::-1].index(step)
            value, merges = value.values[last], False
        return not (isinstance(value, ast.Constant) and value.value == current)


def config_writes(project: Project) -> list[ConfigWrite]:
    """Return each statement of the project that changes the config of a module-level domain."""
    if project.config_writes is None:
        # Any module can hold a helper that gets the config under another name.
        reads = any("config" in source.text for source in project.sources)
        sources = project.sources if reads else []
        calls = calls_by_function(project) if reads else {}
        project.config_writes = [
            write
            for source in sources
            for write in _Reader(source, project, calls).writes()
        ]
    return project.config_writes


class _Reader:
    """Read the config writes of one module."""

    def __init__(self, source: SourceFile, project: Project, calls: Calls) -> None:
        self.source = source
        self.project = project
        self.calls = calls
        self.scope = Scope.of(source, project)

    def writes(self) -> Iterator[ConfigWrite]:
        for node in ast.walk(self.source.tree):
            for target, value, merges in _changes(node):
                for info, keys in self._places(target, node):
                    given = value
                    if isinstance(node, ast.Call):
                        keys, given = _called(node, keys, value)
                    line = target.lineno
                    yield ConfigWrite(info, self.source, line, keys, given, merges)

    def _places(
        self, target: ast.expr, at: ast.AST
    ) -> Iterator[tuple[DomainInfo, tuple[str | None, ...]]]:
        """Yield each domain whose config ``target`` can be in, with the keys that lead there."""
        waiting: list[tuple[Scope, ast.expr, ast.AST, tuple[str | None, ...]]] = [
            (self.scope, target, at, ())
        ]
        seen = set()
        while waiting:
            scope, expression, at, below = waiting.pop()
            root, above = _root(expression)
            keys = (*above, *below)
            # The limit ends a cycle that adds a key, such as ``node = node["next"]``.
            if (root, keys) in seen or len(keys) > _PROVIDER_DEPTH:
                continue
            seen.add((root, keys))
            if isinstance(root, ast.Attribute) and root.attr == "config":
                for info in self._domains(scope, root.value, at):
                    yield info, keys
            elif isinstance(root, ast.Name):
                waiting.extend(
                    (scope, value, statement, keys)
                    for statement in scope.bindings(root.id, at)
                    for value in _bound_values(statement, root.id)
                )
                waiting.extend(
                    (caller, value, value, keys)
                    for caller, value in passed_values(scope, root, self.calls)
                )

    def _domains(
        self, scope: Scope, receiver: ast.expr, at: ast.AST
    ) -> Iterator[DomainInfo]:
        """Yield each domain that ``receiver`` can name, also as a parameter of a function that is called with it."""
        waiting = [(scope, receiver, at)]
        seen = set()
        while waiting:
            scope, receiver, at = waiting.pop()
            if receiver in seen:
                continue
            seen.add(receiver)
            info = self._domain(scope, receiver, at)
            if info is not None:
                yield info
            waiting.extend(
                (caller, value, value)
                for caller, value in passed_values(scope, receiver, self.calls)
            )

    def _domain(
        self, scope: Scope, receiver: ast.expr, at: ast.AST
    ) -> DomainInfo | None:
        parts = dotted(receiver)
        if len(parts) != 1 or not scope.is_local(parts[0], at):
            return scope.trace(receiver, at)
        for statement in scope.bindings(parts[0], at):
            if not isinstance(statement, ast.ImportFrom):
                continue
            file = self.project.resolve_import(
                scope.source.path, statement.module, statement.level
            )
            for alias in statement.names:
                if file and (alias.asname or alias.name) == parts[0]:
                    return self.project.find_domain(file, alias.name)
        return None


def _root(expression: ast.expr) -> tuple[ast.expr, tuple[str | None, ...]]:
    """Return the expression that ``expression`` reads keys from, with those keys."""
    keys: list[str | None] = []
    while True:
        if isinstance(expression, ast.Subscript):
            keys.append(_text(expression.slice))
            expression = expression.value
        elif (
            isinstance(expression, ast.Call)
            and isinstance(expression.func, ast.Attribute)
            and expression.func.attr in _READERS
            and expression.args
        ):
            keys.append(_text(expression.args[0]))
            expression = expression.func.value
        else:
            return expression, tuple(reversed(keys))


def _bound_values(statement: ast.stmt, name: str) -> Iterator[ast.expr]:
    """Yield each value that an assignment in ``statement`` can give ``name``."""
    if isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value:
        yield statement.value
    for node in ast.walk(statement):
        if isinstance(node, ast.NamedExpr) and node.target.id == name:
            yield node.value


def _changes(node: ast.AST) -> Iterator[tuple[ast.expr, ast.expr | None, bool]]:
    """Yield each expression that ``node`` changes, with its new value and whether that joins the old one."""
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        yield from _assigned(node)
    elif isinstance(node, ast.AugAssign):
        # ``|=`` on a name changes the dict that the name shares with the config.
        yield node.target, node.value, True
    elif isinstance(node, ast.Delete):
        for target in node.targets:
            yield target, None, False
    elif (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _MUTATORS
    ):
        yield node.func.value, None, node.func.attr == "update"


def _assigned(
    node: ast.Assign | ast.AnnAssign,
) -> Iterator[tuple[ast.expr, ast.expr | None, bool]]:
    """Yield what ``_changes`` yields for each target of an assignment, except a plain name."""
    if node.value is None:
        return
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        for each, value in _unpacked(target, node.value):
            if not isinstance(each, ast.Name):
                yield each, value, False


def _unpacked(
    target: ast.expr, value: ast.expr | None
) -> Iterator[tuple[ast.expr, ast.expr | None]]:
    """Yield each target that an assignment to ``target`` fills, with its value when the source shows it."""
    if isinstance(target, ast.Starred):
        yield from _unpacked(target.value, None)
    elif isinstance(target, (ast.Tuple, ast.List)):
        values: list[ast.expr | None] = [None] * len(target.elts)
        if (
            isinstance(value, (ast.Tuple, ast.List))
            and len(value.elts) == len(target.elts)
            and not any(
                isinstance(each, ast.Starred) for each in (*target.elts, *value.elts)
            )
        ):
            values = list(value.elts)
        for each, given in zip(target.elts, values, strict=True):
            yield from _unpacked(each, given)
    else:
        yield target, value


def _called(
    call: ast.Call, keys: tuple[str | None, ...], value: ast.expr | None
) -> tuple[tuple[str | None, ...], ast.expr | None]:
    """Return the keys and the value that a call such as ``update()`` changes."""
    assert isinstance(call.func, ast.Attribute)
    method, arguments = call.func.attr, call.args
    if method in ("pop", "setdefault") and arguments:
        given = arguments[1] if method == "setdefault" and arguments[1:] else None
        return (*keys, _text(arguments[0])), given
    if method == "update" and len(arguments) == 1 and not call.keywords:
        return keys, arguments[0]
    if method == "update" and not arguments:
        names: list[ast.expr | None] = [
            ast.Constant(k.arg) if k.arg else None for k in call.keywords
        ]
        return keys, ast.Dict(keys=names, values=[k.value for k in call.keywords])
    return keys, value


def _text(expression: ast.expr) -> str | None:
    if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
        return expression.value
    return None
