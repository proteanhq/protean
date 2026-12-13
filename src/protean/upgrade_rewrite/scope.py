"""Name lookups in one module: what a name is bound to at a given node."""

from __future__ import annotations

import ast
from functools import cached_property

from protean.upgrade_rewrite.project import DomainInfo, Project, module_domains
from protean.upgrade_rewrite.source import SourceFile

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


class Scope:
    """Answer which binding a name has at a node of one module."""

    def __init__(self, source: SourceFile, project: Project) -> None:
        self.source = source
        self.project = project
        self._bindings: dict[ast.AST, set[str]] = {}
        self._classes: dict[ast.AST, dict[str, list[ast.ClassDef]]] = {}

    def enclosing_functions(self, node: ast.AST) -> list[ast.AST]:
        """Return the functions that hold ``node``, innermost first."""
        found: list[ast.AST] = []
        current = self.source.parents.get(node)
        while current is not None:
            if isinstance(current, FUNCTIONS):
                found.append(current)
            current = self.source.parents.get(current)
        return found

    def in_function(self, node: ast.AST) -> bool:
        return bool(self.enclosing_functions(node))

    def is_local(self, name: str, node: ast.AST) -> bool:
        """Return whether a function around ``node`` binds ``name``."""
        return any(name in self._bound_in(f) for f in self.enclosing_functions(node))

    def _bound_in(self, function: ast.AST) -> set[str]:
        if function not in self._bindings:
            names: set[str] = set()
            arguments = function.args  # type: ignore[attr-defined]
            for arg in (
                *arguments.posonlyargs,
                *arguments.args,
                *arguments.kwonlyargs,
                arguments.vararg,
                arguments.kwarg,
            ):
                if arg is not None:
                    names.add(arg.arg)
            for node in ast.walk(function):
                names.update(_bound_names(node, function))
            self._bindings[function] = names
        return self._bindings[function]

    @cached_property
    def imported(self) -> dict[str, tuple[str | None, int, str]]:
        """Return each module-level ``from`` import: local name to module, level and name."""
        found = {}
        for statement in self.source.tree.body:
            if isinstance(statement, ast.ImportFrom):
                for alias in statement.names:
                    found[alias.asname or alias.name] = (
                        statement.module,
                        statement.level,
                        alias.name,
                    )
        return found

    @cached_property
    def local_domains(self) -> set[str]:
        return set(module_domains(self.source.tree))

    def trace(self, receiver: ast.expr, at: ast.AST) -> DomainInfo | None:
        """Return the module-level ``Domain(...)`` that ``receiver`` names at ``at``.

        ``None`` means the source does not trace it, as for a fixture argument
        or ``self.domain``.
        """
        if not isinstance(receiver, ast.Name) or self.is_local(receiver.id, at):
            return None
        if receiver.id in self.local_domains:
            return self.project.domain(self.source.path, receiver.id)
        imported = self.imported.get(receiver.id)
        if imported is None:
            return None
        module, level, name = imported
        file = self.project.resolve_import(self.source.path, module, level)
        return self.project.domain(file, name) if file else None

    def find_class(self, name: str, at: ast.AST) -> ast.ClassDef | None:
        """Return the class statement that ``name`` names at ``at`` in this module."""
        scopes = [*self.enclosing_functions(at), self.source.tree]
        for scope in scopes:
            candidates = self._classes_in(scope).get(name)
            if candidates:
                before = [c for c in candidates if c.lineno <= at.lineno]  # type: ignore[attr-defined]
                return before[-1] if before else candidates[0]
            if scope is not self.source.tree and name in self._bound_in(scope):
                return None
        return None

    def _classes_in(self, scope: ast.AST) -> dict[str, list[ast.ClassDef]]:
        if scope not in self._classes:
            found: dict[str, list[ast.ClassDef]] = {}
            body = scope.body if isinstance(scope.body, list) else []  # type: ignore[attr-defined]
            for node in _statements(body):
                if isinstance(node, ast.ClassDef):
                    found.setdefault(node.name, []).append(node)
            self._classes[scope] = found
        return self._classes[scope]


def _bound_names(node: ast.AST, function: ast.AST) -> set[str]:
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return {node.id}
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return {(a.asname or a.name).split(".")[0] for a in node.names}
    if isinstance(node, (*FUNCTIONS[:2], ast.ClassDef)) and node is not function:
        return {node.name}
    return set()


def _statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Return the statements of ``body``, with those of nested blocks, outside nested scopes."""
    found: list[ast.stmt] = []
    for statement in body:
        found.append(statement)
        if isinstance(statement, (*FUNCTIONS[:2], ast.ClassDef)):
            continue
        for name in ("body", "orelse", "finalbody"):
            found.extend(_statements(getattr(statement, name, None) or []))
        for handler in getattr(statement, "handlers", None) or []:
            found.extend(_statements(handler.body))
        for case in getattr(statement, "cases", None) or []:
            found.extend(_statements(case.body))
    return found
