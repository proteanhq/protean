"""Find the classes that a field can hold when the source does not settle its type."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses
from protean.upgrade_rewrite.scope import FUNCTIONS, class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile


@dataclass(frozen=True)
class Unsettled:
    """A field type that names no single class."""

    module: ModuleContext = field(compare=False)
    expression: ast.expr
    # The field statement, whose scope the names of ``expression`` are read in.
    at: ast.stmt


@dataclass(frozen=True, eq=False)
class _Step:
    """An expression that the type of ``origin`` leads to."""

    module: ModuleContext
    node: ast.AST
    at: ast.AST
    origin: Unsettled


class HeldTypes:
    """Answer which field of unsettled type can hold a class.

    One walk serves every field and reads each statement once, so memory follows the
    size of the source. A set of names per field would grow with their product.
    """

    def __init__(self, classes: ProjectClasses, fields: Iterable[Unsettled]) -> None:
        self.classes = classes
        self._fields = list(fields)

    def holder(self, ref: ClassRef) -> Unsettled | None:
        """Return a field whose type leads to ``ref`` through other names, or ``None``."""
        return self._reached.get(ref.cls)

    @cached_property
    def _reached(self) -> dict[ast.ClassDef, Unsettled]:
        reached: dict[ast.ClassDef, Unsettled] = {}
        read: set[ast.AST] = set()
        waiting = [
            _Step(each.module, each.expression, each.at, each) for each in self._fields
        ]
        while waiting:
            step = waiting.pop()
            for module, statement in self._bindings(step):
                if statement in read:
                    continue
                read.add(statement)
                if isinstance(statement, ast.ClassDef):
                    reached[statement] = step.origin
                    continue
                waiting.extend(
                    _Step(module, value, value, step.origin)
                    for value in _values(statement)
                )
        return reached

    def _bindings(self, step: _Step) -> Iterator[tuple[ModuleContext, ast.stmt]]:
        """Yield each statement that gives a name in the expression of ``step`` its value."""
        for node in ast.walk(step.node):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                yield from self._named(step.module, node.id, step.at)
            elif isinstance(node, ast.Attribute):
                yield from self._attribute(step.module, node, step.at)

    def _named(
        self, module: ModuleContext, name: str, at: ast.AST
    ) -> Iterator[tuple[ModuleContext, ast.stmt]]:
        """Yield each statement that binds ``name`` as ``at`` reads it, imports followed."""
        statements = [
            *_class_level(module, name, at),
            *module.scope.bindings(name, at),
        ]
        yield from self._followed(module, name, statements, set())

    def _attribute(
        self, module: ModuleContext, node: ast.Attribute, at: ast.AST
    ) -> Iterator[tuple[ModuleContext, ast.stmt]]:
        """Yield each statement that binds the last part of ``node`` in a module or a class."""
        parts = dotted(node)
        if not parts:
            return
        owner = self.classes.resolve(module, node.value, at)
        if owner is not None:
            for statement, names in class_bindings(owner.cls):
                if node.attr in names:
                    yield owner.module, statement
            return
        path, level = module.scope.module_of(parts[0])
        if path is not None:
            dotted_path = ".".join([*path, *parts[1:-1]])
            yield from self._in_module(module, dotted_path, level, node.attr, set())

    def _in_module(
        self,
        module: ModuleContext,
        path: str | None,
        level: int,
        name: str,
        seen: set[tuple[SourceFile, str]],
    ) -> Iterator[tuple[ModuleContext, ast.stmt]]:
        """Yield each statement that binds ``name`` in the module that an import names."""
        project = self.classes.project
        file = project.resolve_import(module.source.path, path, level)
        source = project.parse(file).source if file is not None else None
        if source is None:
            return
        target = self.classes.module(source)
        yield from self._followed(
            target, name, target.scope.bindings(name, source.tree), seen
        )

    def _followed(
        self,
        module: ModuleContext,
        name: str,
        statements: list[ast.stmt],
        seen: set[tuple[SourceFile, str]],
    ) -> Iterator[tuple[ModuleContext, ast.stmt]]:
        """Yield ``statements``, with what an import brings in place of the import."""
        if (module.source, name) in seen:
            return
        seen.add((module.source, name))
        for path, level, original in _origins(module, name, statements):
            yield from self._in_module(module, path, level, original, seen)
        for statement in statements:
            if not isinstance(statement, (ast.Import, ast.ImportFrom)):
                yield module, statement


def _origins(
    module: ModuleContext, name: str, statements: list[ast.stmt]
) -> list[tuple[str | None, int, str]]:
    """Return the module, level and name of each import that can bind ``name``.

    A star import counts only when no statement binds the name.
    """
    if not statements:
        stars = module.scope.star_imports
        return [(path, level, name) for path, level, _conditional in stars]
    return [
        (statement.module, statement.level, alias.name)
        for statement in statements
        if isinstance(statement, ast.ImportFrom)
        for alias in statement.names
        if name == (alias.asname or alias.name)
    ]


def _class_level(module: ModuleContext, name: str, at: ast.AST) -> list[ast.stmt]:
    """Return the other statements that bind ``name`` in the class body that holds ``at``."""
    parents = module.source.parents
    inner, around = at, parents.get(at)
    while around is not None and not isinstance(around, (ast.ClassDef, *FUNCTIONS)):
        inner, around = around, parents.get(around)
    if not isinstance(around, ast.ClassDef):
        return []
    return [
        statement
        for statement, names in class_bindings(around)
        if name in names and statement is not inner
    ]


def _values(statement: ast.stmt) -> list[ast.expr]:
    """Return the expressions that give the names of ``statement`` their values."""
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return [
            node.value
            for node in ast.walk(statement)
            if isinstance(node, (ast.Return, ast.Yield)) and node.value is not None
        ]
    return [
        child
        for child in ast.iter_child_nodes(statement)
        if isinstance(child, ast.expr)
    ]
