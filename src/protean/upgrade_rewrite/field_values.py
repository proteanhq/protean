"""Read which Protean field call a statement of a class body stands for."""

from __future__ import annotations

import ast
import builtins
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import TYPE_CHECKING

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_names import (
    FIELD_KINDS,
    FIELD_MODULES,
    NEW_FUNCTIONS,
    NEW_MODULES,
    quoted_expression,
    resolve_field,
    resolve_new,
)
from protean.upgrade_rewrite.scope import FUNCTIONS, class_bindings, dotted

if TYPE_CHECKING:
    from protean.upgrade_rewrite.classes import ProjectClasses


@dataclass(frozen=True)
class FieldValue:
    """A Protean field call, and the module that holds it."""

    module: ModuleContext
    kind: str
    call: ast.Call


class Other(Enum):
    """What a value is when it is no field call that the source settles."""

    NO_FIELD = auto()
    # The value may be a field.
    UNSETTLED = auto()


Reading = FieldValue | Other


@dataclass(frozen=True)
class Binding:
    """What a name stands for: a node of the project, or a name outside it."""

    module: ModuleContext | None = None
    # The statement that binds the name, or the tree of a module.
    node: ast.stmt | ast.Module | None = None
    # The dotted path of a name outside the project.
    external: str = ""


_Seen = frozenset[tuple[Path, ast.AST, str]]

# Expressions that make a value of their own.
_LITERALS = (
    ast.Constant,
    ast.JoinedStr,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.Lambda,
    ast.Compare,
    ast.BinOp,
    ast.UnaryOp,
)
_DEFINITIONS = (*FUNCTIONS[:2], ast.ClassDef, ast.Module)


class FieldReader:
    """Follow the names in a class body to the field calls they stand for."""

    def __init__(self, classes: ProjectClasses) -> None:
        self.classes = classes

    def statement(self, module: ModuleContext, statement: ast.stmt) -> Reading:
        """Return the field that ``statement`` declares on its class.

        An annotation that names a type from outside the project is no field.
        """
        if isinstance(statement, _DEFINITIONS):
            return Other.NO_FIELD
        if isinstance(statement, ast.Assign):
            if all(isinstance(target, ast.Name) for target in statement.targets):
                return self._value(module, statement.value, statement, frozenset())
            return self._unpacked(module, statement)
        if isinstance(statement, ast.AnnAssign):
            if statement.value is not None:
                value = self._value(module, statement.value, statement, frozenset())
                if value is not Other.NO_FIELD:
                    return value
            return self._annotation(module, statement.annotation, statement)
        if isinstance(statement, (ast.Import, ast.ImportFrom)):
            names = [
                (alias.asname or alias.name).split(".")[0] for alias in statement.names
            ]
            found_all = [
                self._imported(module, statement, name, frozenset()) for name in names
            ]
            if not all(found_all):
                return Other.UNSETTLED
            return _combine(
                self._read(each, frozenset()) for found in found_all for each in found
            )
        return Other.UNSETTLED

    def _unpacked(self, module: ModuleContext, statement: ast.Assign) -> Reading:
        """Read an assignment that spreads its value over several names."""
        if not isinstance(statement.value, (ast.Tuple, ast.List)):
            return Other.UNSETTLED
        return _combine(
            self._value(module, element, statement, frozenset())
            for element in statement.value.elts
        )

    def _annotation(
        self, module: ModuleContext, annotation: ast.expr, at: ast.stmt
    ) -> Reading:
        if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
            parsed = quoted_expression(annotation.value)
            if parsed is None:
                return Other.NO_FIELD
            annotation = parsed
        if isinstance(annotation, ast.Call):
            return self._call(module, annotation, at, frozenset())
        if not isinstance(annotation, (ast.Name, ast.Attribute)):
            return Other.NO_FIELD
        # A type from outside the project gives no binding with a node.
        inside = [
            b for b in self._follow(module, annotation, at, frozenset()) if b.node
        ]
        return _combine(self._read(each, frozenset()) for each in inside)

    # --- expressions ----------------------------------------------------------

    def _value(
        self, module: ModuleContext, value: ast.expr, at: ast.AST, seen: _Seen
    ) -> Reading:
        """Return what ``value`` is when the statement ``at`` runs."""
        if isinstance(value, _LITERALS):
            return Other.NO_FIELD
        if isinstance(value, ast.Call):
            return self._call(module, value, at, seen)
        if isinstance(value, ast.IfExp):
            sides = (value.body, value.orelse)
            return _combine(self._value(module, side, at, seen) for side in sides)
        # ``list[str]`` and ``Annotated[...]`` are types. ``FIELDS["code"]`` can be a field.
        generic = isinstance(value, ast.Subscript)
        expression = value.value if isinstance(value, ast.Subscript) else value
        if not isinstance(expression, (ast.Name, ast.Attribute)):
            return Other.UNSETTLED
        found = self._follow(module, expression, at, seen)
        if not found or (
            generic
            and any(isinstance(b.node, (ast.Assign, ast.AnnAssign)) for b in found)
        ):
            return Other.UNSETTLED
        return _combine(self._read(each, seen) for each in found)

    def _read(self, binding: Binding, seen: _Seen) -> Reading:
        """Return what the value behind ``binding`` is."""
        if binding.external:
            return Other.NO_FIELD if _known(binding.external) else Other.UNSETTLED
        if isinstance(binding.node, _DEFINITIONS):
            return Other.NO_FIELD
        value = _single_value(binding.node)
        if value is None or binding.module is None:
            return Other.UNSETTLED
        key = (binding.module.source.path, binding.node, "")
        if key in seen:  # A name that is bound to itself.
            return Other.UNSETTLED
        return self._value(binding.module, value, binding.node, seen | {key})  # type: ignore[arg-type]

    def _call(
        self, module: ModuleContext, call: ast.Call, at: ast.AST, seen: _Seen
    ) -> Reading:
        """Return the field that ``call`` makes."""
        kind = resolve_field(module, call.func) or resolve_new(module, call.func)
        if kind is not None:
            return FieldValue(module, kind, call)
        found = self._callee(module, call.func, at, seen)
        if len(found) != 1:
            return Other.UNSETTLED
        callee = found[0]
        if isinstance(callee.node, ast.ClassDef):
            return self._instance(callee)
        path, _, name = callee.external.rpartition(".")
        if (path in FIELD_MODULES and name in FIELD_KINDS) or (
            path in NEW_MODULES and name in NEW_FUNCTIONS
        ):
            return FieldValue(module, name, call)
        if not _makes_plain_value(path, name):
            return Other.UNSETTLED
        if path == "builtins":  # A builtin class makes a value of its own.
            return Other.NO_FIELD
        # A call such as ``cast(Any, CODE)`` returns its argument.
        arguments = [*call.args, *(keyword.value for keyword in call.keywords)]
        return _combine(self._value(module, each, at, seen) for each in arguments)

    def _callee(
        self, module: ModuleContext, function: ast.expr, at: ast.AST, seen: _Seen
    ) -> list[Binding]:
        """Return what a call runs, through each alias such as ``Text = String``."""
        found = []
        for binding in self._follow(module, function, at, seen):
            value = _single_value(binding.node)
            if value is None or binding.module is None or binding.node is None:
                found.append(binding)
                continue
            key = (binding.module.source.path, binding.node, "call")
            if key in seen:
                return []
            found.extend(
                self._callee(binding.module, value, binding.node, seen | {key})
            )
        return found

    def _instance(self, binding: Binding) -> Reading:
        """Return what a call of a project class makes."""
        assert binding.module is not None and isinstance(binding.node, ast.ClassDef)
        ref = self.classes.ref(binding.module, binding.node)
        plain = not binding.node.bases or self.classes.kind(ref) is not None
        return Other.NO_FIELD if plain else Other.UNSETTLED

    # --- names ----------------------------------------------------------------

    def bindings(
        self, module: ModuleContext, expression: ast.expr, at: ast.AST
    ) -> list[Binding]:
        """Return each binding that a name or a dotted name can have at ``at``.

        An empty list means the source shows none.
        """
        return self._follow(module, expression, at, frozenset())

    def _follow(
        self, module: ModuleContext, expression: ast.expr, at: ast.AST, seen: _Seen
    ) -> list[Binding]:
        """Return the ``bindings`` of ``expression``, leaving out the names in ``seen``."""
        parts = dotted(expression)
        if not parts:
            return []
        found = self._name(module, parts[0], at, seen)
        for part in parts[1:]:
            found = [each for b in found for each in self._member(b, part, seen)]
        return found

    def _name(
        self, module: ModuleContext, name: str, at: ast.AST, seen: _Seen
    ) -> list[Binding]:
        """Return the bindings of ``name``, from the class body, the module or the builtins."""
        cls = module.source.parents.get(at)
        while cls is not None and not isinstance(cls, (*FUNCTIONS, ast.ClassDef)):
            cls = module.source.parents.get(cls)
        if isinstance(cls, ast.ClassDef):
            own = [s for s, names in class_bindings(cls) if name in names]
            found = self._bound(module, [s for s in own if s is not at], name, seen)
            if found:
                return found
        if self.classes.binding_statements(module, name, at) or module.scope.is_local(
            name, at
        ):
            return self._in_module(module, name, at, seen)
        if hasattr(builtins, name):
            return [Binding(external=f"builtins.{name}")]
        return self._in_module(module, name, at, seen)

    def _in_module(
        self, module: ModuleContext, name: str, at: ast.AST, seen: _Seen
    ) -> list[Binding]:
        """Return the bindings of ``name`` around ``at``, the star imports included."""
        key = (module.source.path, module.source.tree, name)
        if key in seen:
            return []
        seen = seen | {key}
        statements = self.classes.binding_statements(module, name, at)
        if statements or module.scope.is_local(name, at):
            return self._bound(module, statements, name, seen)
        return [
            each
            for path, level, _conditional in module.scope.star_imports
            for each in self._from_module(module, path, level, name, seen)
        ]

    def _bound(
        self,
        module: ModuleContext,
        statements: list[ast.stmt],
        name: str,
        seen: _Seen,
    ) -> list[Binding]:
        """Return what ``name`` stands for after each of ``statements``."""
        found = []
        for statement in statements:
            if isinstance(statement, (ast.Import, ast.ImportFrom)):
                found.extend(self._imported(module, statement, name, seen))
            else:
                found.append(Binding(module, statement))
        return found

    def _imported(
        self,
        module: ModuleContext,
        statement: ast.Import | ast.ImportFrom,
        name: str,
        seen: _Seen,
    ) -> list[Binding]:
        """Return what an import statement binds to ``name``."""
        for alias in statement.names:
            if (alias.asname or alias.name).split(".")[0] != name:
                continue
            if isinstance(statement, ast.ImportFrom):
                return self._from_module(
                    module, statement.module, statement.level, alias.name, seen
                )
            path = alias.name if alias.asname else name
            found = self._module(module, path, 0)
            return [found or Binding(external=path)]
        return []

    def _from_module(
        self,
        module: ModuleContext,
        path: str | None,
        level: int,
        name: str,
        seen: _Seen,
    ) -> list[Binding]:
        """Return what ``name`` stands for in the module that an import names."""
        found = self._module(module, path, level)
        if found is not None:
            return self._member(found, name, seen)
        return [] if level else [Binding(external=f"{path}.{name}")]

    def _module(
        self, module: ModuleContext, path: str | None, level: int
    ) -> Binding | None:
        """Return the project module that an import names."""
        project = self.classes.project
        file = project.resolve_import(module.source.path, path, level)
        source = project.parse(file).source if file is not None else None
        return Binding(self.classes.module(source), source.tree) if source else None

    def _member(self, binding: Binding, name: str, seen: _Seen) -> list[Binding]:
        """Return what the attribute ``name`` of ``binding`` stands for."""
        if binding.external:
            return [Binding(external=f"{binding.external}.{name}")]
        module, node = binding.module, binding.node
        if module is None:
            return []
        if isinstance(node, ast.ClassDef):
            bound = [s for s, names in class_bindings(node) if name in names]
            return self._bound(module, bound, name, seen)
        if not isinstance(node, ast.Module):
            return []
        found = self._in_module(module, name, node, seen)
        if found or module.source.path.name != "__init__.py":
            return found
        submodule = self._module(module, name, 1)
        return [submodule] if submodule is not None else []


def _combine(readings: Iterable[Reading]) -> Reading:
    """Return ``NO_FIELD`` when each of ``readings`` is one, a lone reading as it is, else ``UNSETTLED``."""
    found = list(readings)
    if all(each is Other.NO_FIELD for each in found):
        return Other.NO_FIELD
    return found[0] if len(found) == 1 else Other.UNSETTLED


def _single_value(statement: ast.AST | None) -> ast.expr | None:
    """Return the value that an assignment gives to each of its names."""
    if isinstance(statement, ast.AnnAssign):
        return statement.value
    if isinstance(statement, ast.Assign) and all(
        isinstance(target, ast.Name) for target in statement.targets
    ):
        return statement.value
    return None


def _known(path: str) -> bool:
    """Return whether a dotted path is a name of Python or of Protean, which holds no field."""
    top = path.split(".")[0]
    return top in {"builtins", "protean"} or top in sys.stdlib_module_names


def _makes_plain_value(path: str, name: str) -> bool:
    """Return whether a call of ``name`` in the module ``path`` makes no field of its own."""
    if path == "builtins":
        return isinstance(getattr(builtins, name, None), type)
    return _known(path) and path.split(".")[:2] != ["protean", "fields"]
