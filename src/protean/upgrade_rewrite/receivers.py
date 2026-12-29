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

# The classes that one binding can give, with ``None`` for one the source does not show.
_Classes = list[ClassRef | None]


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
        return _receiver([self._loaded(expression)])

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
        return _receiver(
            [self._bound_class(each) for each in self.bindings(name) or []]
        )

    def bindings(self, name: ast.Name) -> list[NameBinding] | None:
        """Return each binding of ``name`` in the scope that holds it.

        ``None`` means that the name comes from another scope, or that the source
        does not show each value it takes, as for a loop variable.
        """
        home = self.home(name)
        if home is None or not self._stays_inside(home, name.id):
            return None
        found, every = self._bindings_in(home, name.id)
        return found if every else None

    def shown_bindings(self, name: ast.Name) -> list[NameBinding]:
        """Return each binding of ``name`` that the source shows, whatever the others are.

        The name can come from a function around it, or from the module. A value
        that ``+=`` adds counts as a binding, and so does the value at the place of
        the name in ``first, second = one, two``.
        """
        if any(name.id in _targets(scope) for scope in self._scopes(name)):
            return []
        return self._bindings_in(self.scope.home(name.id, name), name.id)[0]

    def hides(self, name: str, at: ast.AST) -> bool:
        """Return whether the module binds the builtin ``name`` where ``at`` reads it."""
        return (
            self.scope.is_local(name, at)
            or bool(self.scope.bindings(name, at))
            or any(name in _targets(scope) for scope in self._scopes(at))
        )

    def _bindings_in(self, home: ast.AST, name: str) -> tuple[list[NameBinding], bool]:
        """Return the bindings of ``name`` in ``home``, and whether these are all of them."""
        found: list[NameBinding] = []
        every = True
        if isinstance(home, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.extend(_parameters(home, name))
        for node in _walk_scope(home):
            if _binds_text(node, name):
                every = False
            if not isinstance(node, ast.Name) or node.id != name:
                continue
            if isinstance(node.ctx, ast.Load):
                continue
            binding = self._stored(node)
            every = every and binding is not None
            binding = binding or self._part(node)
            if binding is not None:
                found.append(binding)
        found.sort(key=lambda each: self.module.source.start(each.node))
        return found, every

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

    def _part(self, name: ast.Name) -> NameBinding | None:
        """Return the binding for a value that ``+=`` or an unpacking gives ``name``."""
        parent = self.parents[name]
        if isinstance(parent, ast.AugAssign):
            return NameBinding(name, parent.value)
        # ``first, *rest = ...`` gives ``rest`` a list.
        if isinstance(parent, ast.Starred):
            return NameBinding(name, ast.List([], ast.Load()))
        value = self._unpacked(name)
        return NameBinding(name, value) if value is not None else None

    def _unpacked(self, target: ast.expr) -> ast.expr | None:
        """Return the element that an unpacking assigns to ``target``.

        ``None`` means that the two sides do not pair up element by element.
        """
        parent = self.parents[target]
        if not isinstance(parent, (ast.Tuple, ast.List)):
            return None
        outer = self.parents[parent]
        value = outer.value if isinstance(outer, ast.Assign) else self._unpacked(parent)
        if (
            not isinstance(value, (ast.Tuple, ast.List))
            or len(value.elts) != len(parent.elts)
            or any(
                isinstance(each, ast.Starred) for each in (*parent.elts, *value.elts)
            )
        ):
            return None
        return value.elts[parent.elts.index(target)]

    def _bound_class(self, binding: NameBinding) -> _Classes:
        """Return the classes that ``binding`` gives a name."""
        if binding.annotation is not None:
            return self._annotated(binding.annotation, binding.node)
        if binding.value is None:
            return [None]
        built = self.constructed(binding.value)
        return [built] if built is not None else self._loaded(binding.value)

    def _annotated(self, annotation: ast.expr, at: ast.AST) -> _Classes:
        """Return the classes that an annotation names."""
        if self._reads_type_parameter(annotation, at):
            return [None]
        statement = self.statement(at)
        shape = self.catalog.shapes.read(self.module, annotation, statement)
        if shape.collection:
            return [None]
        if shape.settled:
            return [*shape.classes] or [None]
        return [*shape.classes, *self._namesakes(annotation), None]

    def _reads_type_parameter(self, annotation: ast.expr, at: ast.AST) -> bool:
        """Return whether ``annotation`` names a type parameter of a function or class around ``at``."""
        parameters = {
            parameter.name
            for scope in self._scopes(at)
            for parameter in getattr(scope, "type_params", [])
        }
        return any(each.id in parameters for each in _annotation_names(annotation))

    def _namesakes(self, annotation: ast.expr) -> list[ClassRef]:
        """Return the project classes with the name of a quoted annotation."""
        names = {
            each.id
            for node in ast.walk(annotation)
            if isinstance(node, ast.Constant)
            for each in _annotation_names(node)
        }
        return [each for each in self.classes.all_classes() if each.name in names]

    def statement(self, node: ast.AST) -> ast.stmt:
        """Return the innermost statement that holds ``node``."""
        while not isinstance(node, ast.stmt):
            node = self.parents[node]
        return node

    def _loaded(self, expression: ast.expr) -> _Classes:
        """Return the class ``C`` of ``repository_for(C).get(...)``.

        An object that ``repository_for`` is called on must be able to name a
        domain, as :meth:`Scope.may_be_domain` decides.
        """
        if not isinstance(expression, ast.Call):
            return [None]
        func = expression.func
        source = func.value if isinstance(func, ast.Attribute) else None
        if (
            _called_name(expression) != "get"
            or not isinstance(source, ast.Call)
            or _called_name(source) != "repository_for"
            or len(source.args) != 1
            or (
                isinstance(source.func, ast.Attribute)
                and not self.scope.may_be_domain(source.func.value, source)
            )
        ):
            return [None]
        return [self.catalog.shapes.named(self.module, source.args[0], expression)]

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


def _annotation_names(annotation: ast.expr) -> Iterator[ast.Name]:
    """Yield each name in ``annotation``, those inside quoted text included."""
    for node in ast.walk(annotation):
        if isinstance(node, ast.Name):
            yield node
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            parsed = quoted_expression(node.value)
            if parsed is not None:
                yield from _annotation_names(parsed)


def _called_name(call: ast.Call) -> str:
    """Return the last name of the function that ``call`` runs, or an empty string."""
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else ""


def _receiver(found: list[_Classes]) -> Receiver:
    """Return the receiver whose bindings give ``found``."""
    held = [each for classes in found for each in classes]
    distinct = tuple(dict.fromkeys(each for each in held if each is not None))
    return Receiver(distinct, traced=len(distinct) == 1 and None not in held)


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
