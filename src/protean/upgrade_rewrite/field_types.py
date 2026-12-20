"""Resolve annotation names and Enum declarations for the field-form pass."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.source import SourceFile

_UNKNOWN_MEMBER = object()


@dataclass
class EnumInfo:
    """An Enum class the source resolver can read."""

    annotation: str
    members: dict[str, object]


class TypeNames:
    """Write standard types through bindings that resolve inside the class."""

    def __init__(
        self, module: ModuleContext, cls: ast.ClassDef, changes: ImportChanges
    ) -> None:
        self.module = module
        self.cls = cls
        self.changes = changes

    def scalar(self, kind: str) -> str:
        """Return the annotation for a scalar field kind."""
        simple = {
            "String": "str",
            "Text": "str",
            "Integer": "int",
            "Float": "float",
            "Boolean": "bool",
        }
        if kind in simple:
            return simple[kind]
        if kind == "Decimal":
            return self._standard("decimal", "Decimal")
        if kind == "Date":
            return self._standard("datetime", "date")
        if kind == "DateTime":
            return self._standard("datetime", "datetime")
        raise ValueError(f"no scalar annotation for {kind}")

    def any(self) -> str:
        """Return the module's preferred spelling of ``typing.Any``."""
        imported = self._direct("typing", "Any")
        if imported is not None:
            return imported
        bound = self._module_binding("typing")
        if bound is not None:
            return f"{bound}.Any"
        if self._free("Any"):
            self.changes.require("typing", "Any")
            return "Any"
        if self._free("typing"):
            self.changes.plain.add("typing")
            return "typing.Any"
        alias = self._alias("Any")
        self.changes.require("typing", "Any", alias)
        return alias

    def _standard(self, module: str, name: str) -> str:
        imported = self._direct(module, name)
        if imported is not None:
            return imported
        bound = self._module_binding(module)
        if bound is not None:
            return f"{bound}.{name}"
        if self._free(module):
            self.changes.plain.add(module)
            return f"{module}.{name}"
        if self._free(name):
            self.changes.require(module, name)
            return name
        alias = self._alias(name)
        self.changes.require(module, name, alias)
        return alias

    def _direct(self, module: str, name: str) -> str | None:
        """Return a ``from`` import binding that always runs and nothing shadows."""
        scope = self.module.scope
        return next(
            (
                local
                for local, (imported_module, level, imported_name) in (
                    scope.imported.items()
                )
                if imported_module == module
                and not level
                and imported_name == name
                and local not in scope.conditional_imports
                and local not in scope.module_names
                and not class_binds(self.cls, local)
            ),
            None,
        )

    def _module_binding(self, module: str) -> str | None:
        """Return a module binding that always runs and nothing shadows."""
        scope = self.module.scope
        return next(
            (
                local
                for local, imported in scope.modules.items()
                if imported == module
                and local not in scope.imported
                and local not in scope.conditional_imports
                and local not in scope.module_names
                and not class_binds(self.cls, local)
            ),
            None,
        )

    def _free(self, name: str) -> bool:
        scope = self.module.scope
        return (
            name not in scope.imported
            and name not in scope.modules
            and name not in scope.module_names
            and not class_binds(self.cls, name)
        )

    def _alias(self, name: str) -> str:
        alias = f"_protean_{name.lower()}"
        while not self._free(alias):
            alias += "_"
        return alias


def class_binds(cls: ast.ClassDef, name: str) -> bool:
    """Return whether the class body binds ``name``."""
    for statement in cls.body:
        if _definition_binds(statement, name) or _import_binds(statement, name):
            return True
        if any(
            isinstance(node, ast.Name) and node.id == name
            for target in _binding_targets(statement)
            for node in ast.walk(target)
        ):
            return True
        if _walrus_binds(statement, name):
            return True
    return False


def _definition_binds(statement: ast.stmt, name: str) -> bool:
    return (
        isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and statement.name == name
    )


def _import_binds(statement: ast.stmt, name: str) -> bool:
    if not isinstance(statement, (ast.Import, ast.ImportFrom)):
        return False
    return any(
        alias.name == "*" or (alias.asname or alias.name.split(".", 1)[0]) == name
        for alias in statement.names
    )


def _binding_targets(statement: ast.stmt) -> list[ast.AST]:
    if isinstance(statement, ast.Assign):
        return list(statement.targets)
    if isinstance(statement, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
        return [statement.target]
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return [item.optional_vars for item in statement.items if item.optional_vars]
    return []


def _walrus_binds(statement: ast.stmt, name: str) -> bool:
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    return any(
        isinstance(node, ast.NamedExpr)
        and isinstance(node.target, ast.Name)
        and node.target.id == name
        for node in ast.walk(statement)
    )


class EnumResolver:
    """Read Enum classes without importing application code."""

    def __init__(self, module: ModuleContext) -> None:
        self.module = module

    def resolve(self, expression: ast.expr) -> EnumInfo | None:
        """Return the Enum declaration ``expression`` resolves to."""
        annotation = self.module.source.segment(expression)
        found = self._class(expression)
        if found is None:
            return None
        _source, cls = found
        members = {}
        for statement in cls.body:
            if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
                continue
            target = statement.targets[0]
            if not isinstance(target, ast.Name):
                continue
            try:
                value = ast.literal_eval(statement.value)
            except (ValueError, TypeError):
                value = _UNKNOWN_MEMBER
            members[target.id] = value
        return EnumInfo(annotation, members)

    def _class(self, expression: ast.expr) -> tuple[SourceFile, ast.ClassDef] | None:
        if isinstance(expression, ast.Name):
            local = next(
                (
                    statement
                    for statement in self.module.source.tree.body
                    if isinstance(statement, ast.ClassDef)
                    and statement.name == expression.id
                    and _is_enum(statement)
                ),
                None,
            )
            if local is not None:
                return self.module.source, local
            imported = self.module.scope.imported.get(expression.id)
            if imported is None:
                return None
            module, level, name = imported
            file = self.module.project.resolve_import(
                self.module.source.path, module, level
            )
            return self._in_file(file, name, frozenset()) if file else None
        parts = _dotted(expression)
        if len(parts) < 2:
            return None
        root, *path = parts
        class_name = path.pop()
        module_path = self._module_path(root, path)
        if module_path is None:
            return None
        module_name, level = module_path
        file = self.module.project.resolve_import(
            self.module.source.path, module_name, level
        )
        return self._in_file(file, class_name, frozenset()) if file else None

    def _module_path(self, root: str, path: list[str]) -> tuple[str, int] | None:
        if root in self.module.scope.modules:
            base = self.module.scope.modules[root]
            level = 0
        else:
            imported = self.module.scope.imported.get(root)
            if imported is None:
                return None
            module, level, name = imported
            base = ".".join(part for part in (module, name) if part)
        return ".".join([base, *path]), level

    def _in_file(
        self, file: Path, name: str, seen: frozenset[tuple[Path, str]]
    ) -> tuple[SourceFile, ast.ClassDef] | None:
        source = self.module.project.parse(file).source
        key = (file, name)
        if source is None or key in seen:
            return None
        cls = _enum_in_source(source, name)
        if cls is not None:
            return source, cls
        origin = self._reexported(source, name)
        if origin is None:
            return None
        target, imported_name = origin
        return self._in_file(target, imported_name, seen | {key})

    def _reexported(self, source: SourceFile, name: str) -> tuple[Path, str] | None:
        """Return the module and name whose import re-exports ``name``."""
        for statement in source.tree.body:
            if not isinstance(statement, ast.ImportFrom):
                continue
            for alias in statement.names:
                if (alias.asname or alias.name) != name:
                    continue
                target = self.module.project.resolve_import(
                    source.path, statement.module, statement.level
                )
                if target is not None:
                    return target, alias.name
        return None


def _enum_in_source(source: SourceFile, name: str) -> ast.ClassDef | None:
    """Return the readable Enum declaration called ``name`` in ``source``."""
    return next(
        (
            statement
            for statement in source.tree.body
            if isinstance(statement, ast.ClassDef)
            and statement.name == name
            and _is_enum(statement)
        ),
        None,
    )


def _is_enum(cls: ast.ClassDef) -> bool:
    names = set()
    for base in cls.bases:
        parts = _dotted(base)
        if parts:
            names.add(parts[-1])
    return bool(names & {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"})


def _dotted(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return []
