"""Resolve annotation names and Enum declarations for the field-form pass."""

from __future__ import annotations

import ast
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.imports import ImportChanges
from protean.upgrade_rewrite.project import Project
from protean.upgrade_rewrite.scope import Scope
from protean.upgrade_rewrite.source import SourceFile

_UNKNOWN_MEMBER = object()
# The standard library classes that ``mixes_values`` reads as neither ``str`` nor ``int``.
_OTHER_VALUE_CLASSES = {
    "datetime.date",
    "datetime.datetime",
    "datetime.time",
    "datetime.timedelta",
    "decimal.Decimal",
    "uuid.UUID",
}
# The builtin types that ``mixes_values`` reads as neither ``str`` nor ``int`` before ``Enum``.
_OTHER_VALUE_BUILTINS = {"bytes", "complex", "float", "frozenset", "tuple"}
_STANDARD_ENUMS = {"Enum", "IntEnum", "StrEnum", "Flag", "IntFlag"}
_FUNCTION_SCOPES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.Lambda,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
)


@dataclass
class EnumInfo:
    """An Enum class the source resolver can read."""

    annotation: str
    cls: ast.ClassDef
    scope: Scope

    @cached_property
    def members(self) -> dict[str, object]:
        """Return the value of each member that the class body shows."""
        return enum_members(self.cls)


class TypeNames:
    """Write standard types through bindings that resolve inside the class.

    ``bound`` returns whether the module binds a name before the class runs.
    """

    def __init__(
        self,
        module: ModuleContext,
        cls: ast.ClassDef,
        changes: ImportChanges,
        bound: Callable[[str], bool] = lambda name: True,
    ) -> None:
        self.module = module
        self.cls = cls
        self.changes = changes
        self.bound = bound

    def scalar(self, kind: str) -> str:
        """Return the annotation for a scalar field kind."""
        simple = {
            "String": "str",
            "Text": "str",
            "Identifier": "str",
            "Integer": "int",
            "Float": "float",
            "Boolean": "bool",
        }
        if kind in simple:
            return simple[kind]
        if kind == "Decimal":
            return self.standard("decimal", "Decimal")
        if kind == "Date":
            return self.standard("datetime", "date")
        if kind == "DateTime":
            return self.standard("datetime", "datetime")
        raise ValueError(f"no scalar annotation for {kind}")

    def identity(self, identity_type: str) -> str:
        """Return the annotation for a domain's ``identity_type`` setting."""
        if identity_type == "uuid":
            return self.standard("uuid", "UUID")
        return {"string": "str", "integer": "int"}[identity_type]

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

    def standard(self, module: str, name: str) -> str:
        """Return the spelling of ``name`` from the standard library's ``module``."""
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
                and not shadows(self.module, self.cls, local)
                and self.bound(local)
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
                and not shadows(self.module, self.cls, local)
                and self.bound(local)
            ),
            None,
        )

    def _free(self, name: str) -> bool:
        scope = self.module.scope
        return (
            name not in scope.imported
            and name not in scope.modules
            and name not in scope.module_names
            and not shadows(self.module, self.cls, name)
        )

    def _alias(self, name: str) -> str:
        alias = f"_protean_{name.lower()}"
        while not self._free(alias):
            alias += "_"
        return alias


def shadows(module: ModuleContext, cls: ast.ClassDef, name: str) -> bool:
    """Return whether the class body or a function around it binds ``name``."""
    return class_binds(cls, name) or module.scope.is_local(name, cls)


# The names that each class body binds, kept while its class statement is in use. No
# pass changes a syntax tree, so the answer for a class statement never changes.
# ``*`` stands for a star import, which may bind any name.
_class_names: weakref.WeakKeyDictionary[ast.ClassDef, frozenset[str]] = (
    weakref.WeakKeyDictionary()
)


def class_binds(cls: ast.ClassDef, name: str) -> bool:
    """Return whether the class body binds ``name``."""
    if cls not in _class_names:
        _class_names[cls] = _class_bound_names(cls)
    names = _class_names[cls]
    return name in names or "*" in names


def _class_bound_names(cls: ast.ClassDef) -> frozenset[str]:
    names: set[str] = set()
    for statement in cls.body:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(statement.name)
            continue
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            names.update(
                alias.name
                if alias.name == "*"
                else alias.asname or alias.name.split(".", 1)[0]
                for alias in statement.names
            )
            continue
        names.update(
            node.id
            for target in _binding_targets(statement)
            for node in ast.walk(target)
            if isinstance(node, ast.Name)
        )
        names.update(
            node.target.id
            for node in ast.walk(statement)
            if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name)
        )
    return frozenset(names)


def _binding_targets(statement: ast.stmt) -> list[ast.AST]:
    if isinstance(statement, ast.Assign):
        return list(statement.targets)
    if isinstance(statement, (ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor)):
        return [statement.target]
    if isinstance(statement, (ast.With, ast.AsyncWith)):
        return [item.optional_vars for item in statement.items if item.optional_vars]
    return []


class EnumResolver:
    """Read Enum classes without importing application code."""

    def __init__(self, module: ModuleContext) -> None:
        self.module = module

    def resolve(self, expression: ast.expr) -> EnumInfo | None:
        """Return the Enum declaration ``expression`` resolves to.

        Returns ``None`` when a module binds the name more than once or
        outside a top-level statement, since the source alone does not show
        which binding the field reads.
        """
        annotation = self.module.source.segment(expression)
        found = self._class(expression)
        if found is None:
            return None
        source, cls = found
        return EnumInfo(annotation, cls, Scope.of(source, self.module.project))

    def _class(self, expression: ast.expr) -> tuple[SourceFile, ast.ClassDef] | None:
        parts = _dotted(expression)
        if not parts or not self._bound_once(self.module.source, parts[0]):
            return None
        if isinstance(expression, ast.Name):
            local = next(
                (
                    statement
                    for statement in self.module.source.tree.body
                    if isinstance(statement, ast.ClassDef)
                    and statement.name == expression.id
                    and is_enum(self.module.scope, statement)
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
        if source is None or key in seen or not self._bound_once(source, name):
            return None
        cls = _enum_in_module(Scope.of(source, self.module.project), name)
        if cls is not None:
            return source, cls
        origin = self._reexported(source, name)
        if origin is None:
            return None
        target, imported_name = origin
        return self._in_file(target, imported_name, seen | {key})

    def _bound_once(self, source: SourceFile, name: str) -> bool:
        return name in single_top_level_bindings(source, self.module.project)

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


def _enum_in_module(scope: Scope, name: str) -> ast.ClassDef | None:
    """Return the readable Enum declaration called ``name`` in the module of ``scope``."""
    return next(
        (
            statement
            for statement in scope.source.tree.body
            if isinstance(statement, ast.ClassDef)
            and statement.name == name
            and is_enum(scope, statement)
        ),
        None,
    )


def enum_members(cls: ast.ClassDef) -> dict[str, object]:
    """Return the literal value of each member that an Enum body assigns, as in ``NAME = value`` or ``NAME: int = value``.

    A computed value gives a marker that equals no literal. Other forms of
    assignment, such as ``A = B = 1``, are left out. So are the names that Python
    makes no member: ``_name_``, ``__name`` and each name in a literal
    ``_ignore_``.
    """
    members: dict[str, object] = {}
    for statement in cls.body:
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
            continue
        targets = _binding_targets(statement)
        target = targets[0]
        if (
            len(targets) != 1
            or not isinstance(target, ast.Name)
            or statement.value is None
        ):
            continue
        try:
            members[target.id] = ast.literal_eval(statement.value)
        except (ValueError, TypeError):
            members[target.id] = _UNKNOWN_MEMBER
    ignored = members.get("_ignore_", ())
    if isinstance(ignored, str):
        ignored = ignored.replace(",", " ").split()
    skipped = ignored if isinstance(ignored, (list, tuple, set, dict)) else ()
    return {
        name: value
        for name, value in members.items()
        if name not in skipped and not _is_reserved_in_enum(name)
    }


def _is_reserved_in_enum(name: str) -> bool:
    """Return whether an Enum body keeps ``name`` as something other than a member."""
    return name.startswith("__") or (name.startswith("_") and name.endswith("_"))


def mixes_values(scope: Scope, cls: ast.ClassDef) -> bool:
    """Return whether the source shows that the values of an Enum are not all ``str`` or all ``int``.

    It reads literals and calls of ``_OTHER_VALUE_CLASSES``, and any other value shows
    nothing. A method that assigns ``_value_``, a base Enum or a class of the project can
    change the values. Only a plain ``Enum``, and one with a type that ``_is_other_type``
    accepts before it, count.
    """
    if _sets_value(cls):
        return False
    bases = _enum_bases(scope, cls)
    if bases == [None, "Enum"]:
        return bool(enum_members(cls)) and _is_other_type(scope, cls.bases[0], cls)
    if bases != ["Enum"]:
        return False
    kinds = {
        type(value)
        for value in enum_members(cls).values()
        if value is not _UNKNOWN_MEMBER
    }
    return _holds_other_class(scope, cls) or (
        bool(kinds) and kinds not in ({str}, {int})
    )


def _sets_value(cls: ast.ClassDef) -> bool:
    """Return whether the body of an Enum assigns ``_value_`` on an object, as ``__new__`` can."""
    return any(
        isinstance(node, ast.Attribute)
        and node.attr == "_value_"
        and isinstance(node.ctx, ast.Store)
        for node in ast.walk(cls)
    )


def _is_other_type(scope: Scope, base: ast.expr, cls: ast.ClassDef) -> bool:
    """Return whether ``base`` names a type of ``_OTHER_VALUE_CLASSES`` or ``_OTHER_VALUE_BUILTINS``."""
    if scope.import_path(base, cls) in _OTHER_VALUE_CLASSES:
        return True
    return (
        isinstance(base, ast.Name)
        and base.id in _OTHER_VALUE_BUILTINS
        and not scope.is_local(base.id, cls)
        and not scope.bindings(base.id, cls)
    )


def refused_enum_reason(text: str) -> str:
    """Return why a field cannot take the Enum ``text``, whose values ``mixes_values`` refuses."""
    return f"Left unchanged: a field takes an Enum whose values are all `str` or all `int`, and `{text}` has other values. Change the values, then run the command again."


def _holds_other_class(scope: Scope, cls: ast.ClassDef) -> bool:
    """Return whether a member's value calls a class of ``_OTHER_VALUE_CLASSES``."""
    members = enum_members(cls)
    return any(
        isinstance(statement.value, ast.Call)
        and scope.import_path(statement.value.func, statement) in _OTHER_VALUE_CLASSES
        for statement in cls.body
        if isinstance(statement, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(target, ast.Name) and target.id in members
            for target in _binding_targets(statement)
        )
    )


def is_enum(scope: Scope, cls: ast.ClassDef) -> bool:
    """Return whether an import shows that a direct base of ``cls`` is a standard Enum class."""
    return any(_enum_bases(scope, cls))


def _enum_bases(scope: Scope, cls: ast.ClassDef) -> list[str | None]:
    """Return the name in ``enum`` of each base of ``cls``, with ``None`` for any other base."""
    return [_enum_base(scope, base, cls) for base in cls.bases]


def _enum_base(scope: Scope, base: ast.expr, cls: ast.ClassDef) -> str | None:
    path = scope.import_path(base, cls)
    if path is None and isinstance(base, ast.Name) and _enum_star(scope, base.id, cls):
        path = f"enum.{base.id}"
    module, _, name = (path or "").rpartition(".")
    return name if module == "enum" and name in _STANDARD_ENUMS else None


def _enum_star(scope: Scope, name: str, cls: ast.ClassDef) -> bool:
    """Return whether ``from enum import *`` can be what binds ``name`` at ``cls``."""
    return (
        not scope.is_local(name, cls)
        and not scope.bindings(name, cls)
        and any(
            module == "enum" and not level for module, level, _ in scope.star_imports
        )
    )


def _dotted(node: ast.AST) -> list[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return []


def single_top_level_bindings(source: SourceFile, project: Project) -> frozenset[str]:
    """Return names bound once in module and class scopes, by a top-level statement.

    A second binding, a conditional one, a class attribute or a ``global``
    write leaves the value at a field declaration unknown from source alone.
    """
    scope = Scope.of(source, project)
    if scope.top_level_names is None:
        scope.top_level_names = _single_top_level_bindings(source)
    return scope.top_level_names


def _single_top_level_bindings(source: SourceFile) -> frozenset[str]:
    tree = source.tree
    counts: dict[str, int] = {}
    declared_global: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            declared_global.update(node.names)
        for name in _bound_names(node):
            if _in_function_scope(source, node):
                continue
            counts[name] = counts.get(name, 0) + 1
    top_level = {
        name
        for statement in tree.body
        for node in ast.walk(statement)
        for name in _bound_names(node)
        if _top_level_binding(statement, node)
    }
    return frozenset(
        name
        for name, count in counts.items()
        if count == 1 and name in top_level and name not in declared_global
    )


def _bound_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return [node.id]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [
            alias.asname or alias.name.split(".")[0]
            for alias in node.names
            if alias.name != "*"
        ]
    if isinstance(node, ast.ExceptHandler) and node.name:
        return [node.name]
    if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
        return [node.name]
    if isinstance(node, ast.MatchMapping) and node.rest:
        return [node.rest]
    return []


def _in_function_scope(source: SourceFile, node: ast.AST) -> bool:
    """Return whether ``node`` binds a name local to a function or comprehension."""
    current = source.parents.get(node)
    while current is not None:
        if isinstance(current, _FUNCTION_SCOPES):
            return True
        current = source.parents.get(current)
    return False


def _top_level_binding(statement: ast.stmt, node: ast.AST) -> bool:
    """Return whether ``statement`` itself binds the name ``node`` binds."""
    if node is statement:
        return isinstance(
            node,
            (
                ast.FunctionDef,
                ast.AsyncFunctionDef,
                ast.ClassDef,
                ast.Import,
                ast.ImportFrom,
            ),
        )
    if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
        return False
    targets = (
        statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    )
    return any(node is target for target in targets)
