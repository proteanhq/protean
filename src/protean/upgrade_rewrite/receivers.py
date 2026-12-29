"""Trace the class of the object that a call is made on, from source alone."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog, Role
from protean.upgrade_rewrite.field_names import quoted_expression
from protean.upgrade_rewrite.scope import FUNCTIONS, _own_bindings, _walk_scope, dotted

_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_SCOPES = (*FUNCTIONS, *_COMPREHENSIONS, ast.ClassDef, ast.Module)
# A first parameter that holds a class, or no instance at all.
_NO_INSTANCE = {"classmethod", "staticmethod"}
_CLASS_METHODS = {"__new__", "__init_subclass__", "__class_getitem__"}


@dataclass(frozen=True)
class Receiver:
    """The classes that an expression can have, as far as the source shows them."""

    candidates: tuple[ClassRef, ...] = ()
    # Every binding of the expression gives the one class in ``candidates``.
    traced: bool = False

    @property
    def ref(self) -> ClassRef | None:
        """Return the one class of the expression, or ``None`` when it is not traced."""
        return self.candidates[0] if self.traced else None


@dataclass(frozen=True)
class NameBinding:
    """One place that gives a name its value."""

    node: ast.AST
    value: ast.expr | None = None
    annotation: ast.expr | None = None


class ReceiverTracer:
    """Answer which element class an expression of one module has."""

    def __init__(self, module: ModuleContext, catalog: FieldCatalog) -> None:
        self.catalog = catalog
        self.classes = catalog.classes
        self.module = self.classes.module(module.source)
        self.scope = self.module.scope
        self.parents = module.source.parents

    def trace(self, expression: ast.expr) -> Receiver:
        """Return the classes that ``expression`` can have where it is written.

        The sources are ``self``, an annotated name, a name bound to a constructor
        call, and ``repository_for(<Class>).get(...)``, bound to a name or used directly.
        """
        if isinstance(expression, ast.Name):
            return self._name(expression)
        found = self._loaded(expression)
        return _receiver([found]) if found is not None else Receiver()

    def constructed(self, expression: ast.expr | None) -> ClassRef | None:
        """Return the project class whose constructor ``expression`` calls."""
        if not isinstance(expression, ast.Call) or not dotted(expression.func):
            return None
        return self.catalog.shapes.named(self.module, expression.func, expression)

    def children(self, ref: ClassRef) -> dict[str, CatalogField]:
        """Return the child list fields of ``ref``, inherited ones included."""
        return {
            name: declared
            for name, declared in self.catalog.fields(ref).items()
            if declared.role is Role.CHILDREN
        }

    @cached_property
    def known_children(self) -> set[str]:
        """Return the child list names of each class that the module declares or imports."""
        return {name for ref in self._known_classes() for name in self.children(ref)}

    def _known_classes(self) -> Iterator[ClassRef]:
        for node in ast.walk(self.module.source.tree):
            if isinstance(node, ast.ClassDef):
                yield self.classes.ref(self.module, node)
            elif isinstance(node, ast.ImportFrom):
                yield from self._imported_classes(node)
            elif isinstance(node, ast.Attribute) and dotted(node):
                found = self.classes.resolve(self.module, node, node)
                if found is not None:
                    yield found

    def _imported_classes(self, statement: ast.ImportFrom) -> Iterator[ClassRef]:
        project = self.module.project
        file = project.resolve_import(
            self.module.source.path, statement.module, statement.level
        )
        source = project.parse(file).source if file is not None else None
        if source is None or file is None:
            return
        names = [alias.name for alias in statement.names]
        if "*" in names:
            names = [s.name for s in source.tree.body if isinstance(s, ast.ClassDef)]
        for name in names:
            origin = project.class_origin(file, name)
            home = project.parse(origin[0]).source if origin is not None else None
            if origin is None or home is None:
                continue
            yield from (
                self.classes.ref(self.classes.module(home), each)
                for each in home.tree.body
                if isinstance(each, ast.ClassDef) and each.name == origin[1]
            )

    # --- names -----------------------------------------------------------

    def _name(self, name: ast.Name) -> Receiver:
        own = self.self_class(name)
        if own is not None:
            return Receiver((own,), traced=True)
        found = [self._bound_class(each) for each in self.bindings(name) or []]
        return _receiver(found) if found else Receiver()

    def bindings(self, name: ast.Name) -> list[NameBinding] | None:
        """Return each binding of ``name`` in the scope that holds it.

        ``None`` means that the name comes from another scope, or that the source
        does not show each value it takes, as for a loop variable.
        """
        home = self.home(name)
        if home is None or not self._stays_inside(home, name.id):
            return None
        found: list[NameBinding] = []
        if isinstance(home, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.extend(_parameters(home, name.id))
        for node in _walk_scope(home):
            if _binds_text(node, name.id):
                return None
            if isinstance(node, ast.Name) and node.id == name.id:
                if isinstance(node.ctx, ast.Load):
                    continue
                binding = self._stored(node)
                if binding is None:
                    return None
                found.append(binding)
        return sorted(found, key=lambda each: self.module.source.start(each.node))

    def home(self, name: ast.Name) -> ast.AST | None:
        """Return the function or module that holds ``name`` when it binds it, else ``None``."""
        for scope in self._scopes(name):
            if isinstance(scope, _COMPREHENSIONS):
                if name.id in _targets(scope):
                    return None
                continue
            if isinstance(scope, (ast.ClassDef, ast.Lambda)):
                return None
            return scope if self.scope.home(name.id, name) is scope else None
        return None

    def _scopes(self, node: ast.AST) -> Iterator[ast.AST]:
        """Yield each scope around ``node``, innermost first."""
        current = self.parents.get(node)
        while current is not None:
            if isinstance(current, _SCOPES):
                yield current
            current = self.parents.get(current)

    def _stays_inside(self, home: ast.AST, name: str) -> bool:
        """Return whether no nested scope of ``home`` can bind ``name``.

        ``global`` and ``nonlocal`` let a function do so, and ``:=`` a comprehension.
        """
        return not any(
            (isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names)
            or (
                isinstance(node, ast.NamedExpr)
                and node.target.id == name
                and isinstance(next(self._scopes(node), None), _COMPREHENSIONS)
            )
            for node in ast.walk(home)
        )

    def _stored(self, name: ast.Name) -> NameBinding | None:
        """Return the binding of a stored name, or ``None`` when its value is not in the source."""
        parent = self.parents[name]
        if isinstance(parent, ast.Assign):
            return NameBinding(name, parent.value)
        if isinstance(parent, ast.AnnAssign):
            return NameBinding(name, parent.value, parent.annotation)
        if isinstance(parent, ast.NamedExpr):
            return NameBinding(name, parent.value)
        return None

    def _bound_class(self, binding: NameBinding) -> list[ClassRef] | None:
        """Return the classes that ``binding`` gives a name, or ``None`` when open."""
        if binding.annotation is not None:
            return self._annotated(binding.annotation, binding.node)
        if binding.value is None:
            return None
        built = self.constructed(binding.value)
        return [built] if built is not None else self._loaded(binding.value)

    def _annotated(self, annotation: ast.expr, at: ast.AST) -> list[ClassRef] | None:
        """Return the classes that an annotation names, with ``None`` for an open one."""
        statement = self.statement(at)
        shape = self.catalog.shapes.read(self.module, annotation, statement)
        if shape.settled and not shape.collection:
            return shape.classes or None
        # A quoted name that several classes have names none of them. Each one is a
        # candidate, so a second entry keeps the name untraced.
        namesakes = self._namesakes(annotation)
        return [*namesakes, *namesakes[:1]] if len(namesakes) > 1 else None

    def _namesakes(self, annotation: ast.expr) -> list[ClassRef]:
        """Return the project classes with the name of a quoted annotation."""
        names = {
            each.id
            for node in ast.walk(annotation)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            for parsed in [quoted_expression(node.value)]
            if parsed is not None
            for each in ast.walk(parsed)
            if isinstance(each, ast.Name)
        }
        return [each for each in self.classes.all_classes() if each.name in names]

    def statement(self, node: ast.AST) -> ast.stmt:
        """Return the innermost statement that holds ``node``."""
        while not isinstance(node, ast.stmt):
            node = self.parents[node]
        return node

    def _loaded(self, expression: ast.expr) -> list[ClassRef] | None:
        """Return the class ``C`` of ``repository_for(C).get(...)``."""
        if not isinstance(expression, ast.Call):
            return None
        func = expression.func
        source = func.value if isinstance(func, ast.Attribute) else None
        if (
            _called_name(expression) != "get"
            or not isinstance(source, ast.Call)
            or _called_name(source) != "repository_for"
            or len(source.args) != 1
        ):
            return None
        found = self.catalog.shapes.named(self.module, source.args[0], expression)
        return [found] if found is not None else None

    def self_class(self, name: ast.expr) -> ClassRef | None:
        """Return the class whose method takes ``name`` as its instance."""
        if not isinstance(name, ast.Name):
            return None
        home = self.scope.home(name.id, name)
        if any(name.id in _targets(scope) for scope in self._scopes(name)):
            return None
        cls = self.parents.get(home)
        if not isinstance(cls, ast.ClassDef) or not isinstance(
            home, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            return None
        decorators = {dotted(each)[-1] for each in home.decorator_list if dotted(each)}
        parameters = [*home.args.posonlyargs, *home.args.args]
        if (
            home.name in _CLASS_METHODS
            or decorators & _NO_INSTANCE
            or not parameters
            or parameters[0].arg != name.id
            or _rebinds(home, name.id)
        ):
            return None
        return self.classes.ref(self.module, cls)


def _called_name(call: ast.Call) -> str:
    """Return the last name of the function that ``call`` runs, or an empty string."""
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else ""


def _receiver(found: list[list[ClassRef] | None]) -> Receiver:
    """Return the receiver whose bindings give ``found``."""
    held = [each for classes in found if classes for each in classes]
    distinct = tuple(dict.fromkeys(held))
    return Receiver(distinct, traced=len(distinct) == 1 and None not in found)


def _parameters(
    function: ast.FunctionDef | ast.AsyncFunctionDef, name: str
) -> list[NameBinding]:
    arguments = function.args
    several = {each.arg for each in (arguments.vararg, arguments.kwarg) if each}
    if name in several:
        return [NameBinding(function)]
    return [
        NameBinding(each, annotation=each.annotation)
        for each in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)
        if each.arg == name
    ]


def _targets(scope: ast.AST) -> set[str]:
    """Return the names that a comprehension binds."""
    return {
        node.id
        for generator in getattr(scope, "generators", [])
        for node in ast.walk(generator.target)
        if isinstance(node, ast.Name)
    }


def _binds_text(node: ast.AST, name: str) -> bool:
    """Return whether ``node`` binds ``name`` without an ``ast.Name``."""
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return node.name == name
    if isinstance(node, ast.MatchMapping):
        return node.rest == name
    if isinstance(
        node,
        (*FUNCTIONS[:2], ast.ClassDef, ast.Import, ast.ImportFrom),
    ):
        return name in _own_bindings(node)
    return False


def _rebinds(function: ast.AST, name: str) -> bool:
    """Return whether the body of ``function`` binds or deletes ``name``."""
    return any(
        _binds_text(node, name)
        or (
            isinstance(node, ast.Name)
            and node.id == name
            and not isinstance(node.ctx, ast.Load)
        )
        for node in _walk_scope(function)
    )
