"""Read what an annotation of the new field form allows a field to hold."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses, is_none
from protean.upgrade_rewrite.field_names import quoted_expression
from protean.upgrade_rewrite.field_types import is_enum
from protean.upgrade_rewrite.field_values import Binding
from protean.upgrade_rewrite.scope import dotted

_ANYTHING = {"builtins.object", "typing.Any"}
_COLLECTIONS = {
    "AbstractSet",
    "Collection",
    "Counter",
    "DefaultDict",
    "Dict",
    "FrozenSet",
    "Iterable",
    "List",
    "Mapping",
    "MutableMapping",
    "MutableSequence",
    "OrderedDict",
    "Sequence",
    "Set",
    "Tuple",
    "defaultdict",
    "deque",
    "dict",
    "frozenset",
    "list",
    "set",
    "tuple",
}
# The collections that refuse an empty value when the field has no default.
_FLOORED_COLLECTIONS = {
    "builtins.dict",
    "builtins.list",
    "builtins.set",
    "typing.Dict",
    "typing.List",
    "typing.Set",
}
# Packages whose types outside ``_COLLECTIONS`` hold one plain value.
_PLAIN_PACKAGES = {"builtins", "datetime", "decimal", "enum", "protean", "uuid"}
# The arguments and functions of a shared type that fill a field.
_FILLING_ARGUMENTS = {"default", "default_factory", "identifier"}
_FILLING_FUNCTIONS = {"auto", "timestamp"}
_ALIASES = (ast.TypeAlias, ast.Assign, ast.AnnAssign)
# The names that a chain of aliases can pass through before the shape counts as unsettled.
_LONGEST_CHAIN = 50


@dataclass
class Shape:
    """What the values of one annotation can be."""

    # The project classes that the annotation names, and those inside ``list[...]``.
    classes: list[ClassRef] = field(default_factory=list)
    items: list[ClassRef] = field(default_factory=list)
    accepts_none: bool = False
    # The value can be a dict or another collection.
    collection: bool = False
    # The source shows each type that the annotation names.
    settled: bool = True

    def add(self, other: Shape) -> None:
        """Allow what ``other`` allows too."""
        self.classes.extend(other.classes)
        self.items.extend(other.items)
        self.accepts_none |= other.accepts_none
        self.collection |= other.collection
        self.settled &= other.settled


class ShapeReader:
    """Read annotations, following each name to the type it stands for."""

    def __init__(self, classes: ProjectClasses) -> None:
        self.classes = classes

    def read(self, module: ModuleContext, annotation: ast.expr, at: ast.stmt) -> Shape:
        """Return the shape of the ``annotation`` that the statement ``at`` holds."""
        return _Reading(self.classes, module, at, frozenset({at})).shape(annotation)

    def named(
        self, module: ModuleContext, expression: ast.expr, at: ast.AST
    ) -> ClassRef | None:
        """Return the project class that ``expression`` names, through a star import too."""
        found = self.classes.resolve(module, expression, at)
        if found is not None or isinstance(expression, ast.Constant):
            return found
        return self.bound_class(self.classes.fields.bindings(module, expression, at))

    def bound_class(self, bindings: list[Binding]) -> ClassRef | None:
        """Return the class statement behind the only one of ``bindings``."""
        if len(bindings) != 1:
            return None
        binding = bindings[0]
        if binding.module is None or not isinstance(binding.node, ast.ClassDef):
            return None
        return self.classes.ref(binding.module, binding.node)


@dataclass
class _Reading:
    """The place of one annotation, and the statements that led to it."""

    classes: ProjectClasses
    module: ModuleContext
    at: ast.stmt
    seen: frozenset[ast.AST]
    quoted: bool = False

    def shape(self, annotation: ast.expr) -> Shape:
        """Return the shape of ``annotation``."""
        if is_none(annotation):
            return Shape(accepts_none=True)
        if isinstance(annotation, ast.Constant):
            return self._quoted_shape(annotation)
        if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
            return self._union([annotation.left, annotation.right])
        if isinstance(annotation, ast.Subscript):
            return self._generic(annotation)
        if isinstance(annotation, (ast.Name, ast.Attribute)):
            return self._name(annotation)
        return Shape(settled=False)

    def _quoted_shape(self, annotation: ast.Constant) -> Shape:
        parsed = (
            quoted_expression(annotation.value)
            if isinstance(annotation.value, str)
            else None
        )
        if parsed is None:
            return Shape(settled=False)
        inner = _Reading(self.classes, self.module, self.at, self.seen, quoted=True)
        return inner.shape(parsed)

    def _union(self, sides: list[ast.expr]) -> Shape:
        found = Shape()
        for side in sides:
            found.add(self.shape(side))
        return found

    def _generic(self, annotation: ast.Subscript) -> Shape:
        """Return the shape of an annotation such as ``list[X]`` or ``Optional[X]``."""
        head = dotted(annotation.value)[-1:]
        inner = annotation.slice
        parts = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        if head == ["Optional"]:
            return self._union([inner, ast.Constant(None)])
        if head == ["Union"]:
            return self._union(parts)
        if head == ["Annotated"]:
            return self._annotated(parts)
        if head == ["Literal"]:
            return Shape(accepts_none=any(is_none(each) for each in parts))
        if head and head[0] in _COLLECTIONS:
            items = self._union(parts)
            held = items.classes if head[0] in {"list", "List"} else []
            return Shape(items=held, collection=True)
        return Shape(settled=False)

    def _annotated(self, parts: list[ast.expr]) -> Shape:
        """Return the shape of ``Annotated``, unsettled when its metadata can fill the field."""
        found = self.shape(parts[0])
        for each in parts[1:]:
            if isinstance(each, ast.Call) and _fills(each):
                found.settled = False
        return found

    def _name(self, annotation: ast.Name | ast.Attribute) -> Shape:
        ref = self.classes.resolve(self.module, annotation, self.at)
        if ref is None and self.quoted:
            text = ast.Constant(".".join(dotted(annotation)))
            ref = self.classes.resolve(self.module, text, self.at)
        if ref is not None:
            return self._project_class(ref)
        found = self.classes.fields.bindings(self.module, annotation, self.at)
        if not found:
            return Shape(settled=False)
        shape = Shape()
        for binding in found:
            shape.add(self._bound(binding))
        return shape

    def _bound(self, binding: Binding) -> Shape:
        """Return the shape of the type behind ``binding``."""
        if binding.external:
            return _outside_shape(binding.external)
        module, node = binding.module, binding.node
        if module is None or node is None or node in self.seen:
            return Shape(settled=False)
        if len(self.seen) > _LONGEST_CHAIN:
            return Shape(settled=False)
        if isinstance(node, ast.ClassDef):
            return self._project_class(self.classes.ref(module, node))
        value = _alias_value(node)
        if value is None:
            return Shape(settled=False)
        assert isinstance(node, ast.stmt)
        inner = _Reading(self.classes, module, node, self.seen | {node}, self.quoted)
        return inner.shape(value)

    def _project_class(self, ref: ClassRef) -> Shape:
        """Return the shape of a project class, unsettled unless it is an element or an ``Enum``."""
        if self.classes.kind(ref) is not None:
            return Shape(classes=[ref])
        scope = self.classes.elements(ref.module).scope
        return Shape(settled=is_enum(scope, ref.cls))


def names_text(
    classes: ProjectClasses, module: ModuleContext, annotation: ast.expr, at: ast.stmt
) -> bool:
    """Return whether ``annotation`` is ``str``, quoted, bare or through a plain alias."""
    return _external_name(classes, module, annotation, at, _unquoted) == "builtins.str"


def refuses_empty(
    classes: ProjectClasses,
    module: ModuleContext,
    annotation: ast.expr,
    at: ast.stmt,
    *,
    required: bool,
) -> bool:
    """Return whether a field with no ``min_length`` of its own refuses an empty value.

    A ``str`` refuses ``""``. A list, a set or a dict refuses an empty one when the
    field is ``required``. A shared type that states a ``min_length`` decides itself.
    """
    name = _external_name(classes, module, annotation, at, _type_without_floor)
    return name == "builtins.str" or (required and name in _FLOORED_COLLECTIONS)


def _external_name(
    classes: ProjectClasses,
    module: ModuleContext,
    annotation: ast.expr,
    at: ast.stmt,
    opened: Callable[[ast.expr], ast.expr | None],
) -> str | None:
    """Return the full name of the type outside the project that ``annotation`` names.

    ``opened`` gives the name inside the annotation, and inside each alias on the way.
    """
    for _ in range(_LONGEST_CHAIN):
        name = opened(annotation)
        if not isinstance(name, (ast.Name, ast.Attribute)):
            return None
        found = classes.fields.bindings(module, name, at)
        if len(found) != 1:
            return None
        [binding] = found
        if binding.external:
            return binding.external
        node = binding.node
        if binding.module is None or not isinstance(node, _ALIASES) or not node.value:
            return None
        module, annotation, at = binding.module, node.value, node
    return None


def _type_without_floor(annotation: ast.expr) -> ast.expr | None:
    """Return the type that ``annotation`` holds, or None when it states a ``min_length``."""
    name = _unquoted(annotation)
    while isinstance(name, ast.Subscript):
        if dotted(name.value)[-1:] != ["Annotated"]:
            return name.value
        if not isinstance(name.slice, ast.Tuple) or any(
            _states_min_length(each) for each in name.slice.elts[1:]
        ):
            return None
        name = _unquoted(name.slice.elts[0])
    return name


def _states_min_length(metadata: ast.expr) -> bool:
    return isinstance(metadata, ast.Call) and any(
        keyword.arg == "min_length" for keyword in metadata.keywords
    )


def _unquoted(annotation: ast.expr) -> ast.expr | None:
    """Return the expression inside a quoted annotation, and any other annotation as it is."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return quoted_expression(annotation.value)
    return annotation


def _alias_value(node: ast.AST) -> ast.expr | None:
    """Return the type that ``type X = ...``, ``X = ...`` or ``X = NewType("X", ...)`` names."""
    if isinstance(node, ast.TypeAlias):
        return node.value
    if not isinstance(node, (ast.Assign, ast.AnnAssign)):
        return None
    value = node.value
    if not isinstance(value, ast.Call):
        return value
    if dotted(value.func)[-1:] == ["NewType"] and len(value.args) == 2:
        return value.args[1]
    return None


def _outside_shape(path: str) -> Shape:
    """Return the shape of a type from outside the project, named by its dotted path."""
    package, _, name = path.rpartition(".")
    if path in _ANYTHING:
        return Shape(accepts_none=True, collection=True)
    if name in _COLLECTIONS:
        return Shape(collection=True)
    return Shape(settled=package.split(".")[0] in _PLAIN_PACKAGES)


def _fills(call: ast.Call) -> bool:
    """Return whether the metadata ``call`` of a shared type can give a field its value."""
    function = dotted(call.func)
    if function and function[-1] in _FILLING_FUNCTIONS:
        return True
    return any(
        keyword.arg is None or keyword.arg in _FILLING_ARGUMENTS
        for keyword in call.keywords
    )
