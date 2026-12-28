"""Find the statements that change the config of a domain after its ``Domain(...)`` call."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass

from protean.upgrade_rewrite.project import DomainInfo, Project
from protean.upgrade_rewrite.scope import Scope, dotted
from protean.upgrade_rewrite.source import SourceFile

_MUTATORS = {"clear", "pop", "popitem", "setdefault", "update"}
_READERS = {"get", "setdefault"}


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

    def changes(self, database: str, provider: str) -> bool:
        """Return whether ``database`` can have another provider than ``provider`` afterwards."""
        path = ["databases", database, "provider"]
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
            value, merges = value.values[names.index(step)], False
        return not (isinstance(value, ast.Constant) and value.value == provider)


def config_writes(project: Project) -> list[ConfigWrite]:
    """Return each statement of the project that changes the config of a module-level domain."""
    if project.config_writes is None:
        project.config_writes = [
            write
            for source in project.sources
            if "config" in source.text
            for write in _Reader(source, project).writes()
        ]
    return project.config_writes


class _Reader:
    """Read the config writes of one module."""

    def __init__(self, source: SourceFile, project: Project) -> None:
        self.source = source
        self.project = project
        self.scope = Scope(source, project)

    def writes(self) -> Iterator[ConfigWrite]:
        for node in ast.walk(self.source.tree):
            for target, value, merges in _changes(node):
                place = self._place(target, node)
                if place is not None:
                    info, keys = place
                    if isinstance(node, ast.Call):
                        keys, value = _called(node, keys, value)
                    line = target.lineno
                    yield ConfigWrite(info, self.source, line, keys, value, merges)

    def _place(
        self, target: ast.expr, at: ast.AST, *, aliases: bool = True
    ) -> tuple[DomainInfo, tuple[str | None, ...]] | None:
        """Return the domain whose config ``target`` is in, with the keys that lead there."""
        keys: list[str | None] = []
        while True:
            if isinstance(target, ast.Subscript):
                keys.append(_text(target.slice))
                target = target.value
            elif (
                isinstance(target, ast.Call)
                and isinstance(target.func, ast.Attribute)
                and target.func.attr in _READERS
                and target.args
            ):
                keys.append(_text(target.args[0]))
                target = target.func.value
            else:
                break
        found: tuple[DomainInfo, tuple[str | None, ...]] | None = None
        if isinstance(target, ast.Attribute) and target.attr == "config":
            info = self._domain(target.value, at)
            found = (info, ()) if info is not None else None
        elif isinstance(target, ast.Name) and aliases:
            found = self._alias(target.id, at)
        return (found[0], (*found[1], *reversed(keys))) if found is not None else None

    def _alias(
        self, name: str, at: ast.AST
    ) -> tuple[DomainInfo, tuple[str | None, ...]] | None:
        """Return the place that ``cfg = domain.config`` gives ``name``."""
        places = (
            self._place(statement.value, statement, aliases=False)
            for statement in self.scope.bindings(name, at)
            if isinstance(statement, ast.Assign)
        )
        return next((place for place in places if place is not None), None)

    def _domain(self, receiver: ast.expr, at: ast.AST) -> DomainInfo | None:
        parts = dotted(receiver)
        if len(parts) == 1 and self.scope.is_local(parts[0], at):
            path = self.scope.local_import(parts[0], at)
            module, _, name = (path or "").rpartition(".")
            file = self.project.resolve_import(self.source.path, module, 0)
            return self.project.find_domain(file, name) if module and file else None
        return self.scope.trace(receiver, at)


def _changes(node: ast.AST) -> Iterator[tuple[ast.expr, ast.expr | None, bool]]:
    """Yield each expression that ``node`` changes, with its new value and whether that joins the old one."""
    if isinstance(node, ast.Assign):
        for target in node.targets:
            if not isinstance(target, ast.Name):
                yield target, node.value, False
    elif isinstance(node, ast.AugAssign) and not isinstance(node.target, ast.Name):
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
