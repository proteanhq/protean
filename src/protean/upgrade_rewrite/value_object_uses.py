"""Find a use of a value object that can give a field its type in a way the command cannot read."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator

from protean.upgrade_rewrite.associations import plain_annotation
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses
from protean.upgrade_rewrite.field_names import quoted_expression, resolve_field
from protean.upgrade_rewrite.scope import (
    FUNCTIONS,
    class_bindings,
    dotted,
    last_name,
)

# The element kinds that a database stores.
STORED_KINDS = {"Aggregate", "Entity", "Projection"}
# A value object inside one of these types adds no stored name to the element.
_ONE_VALUE = {
    "classvar",
    "dict",
    "frozenset",
    "iterable",
    "list",
    "mapping",
    "sequence",
    "set",
    "tuple",
    "type",
}
# The functions and packages whose calls take a class and return no field type.
_READING_BUILTINS = {
    "callable",
    "dir",
    "getattr",
    "hasattr",
    "id",
    "isinstance",
    "issubclass",
    "len",
    "print",
    "repr",
    "str",
    "type",
    "vars",
}
_READING_PACKAGES = {"inspect", "protean", "pytest", "unittest"}
_READING_FUNCTIONS = {
    "typing.TypeVar",
    "typing.assert_type",
    "typing.cast",
    "typing.get_type_hints",
}
_REGISTERING = {"register", "value_object"}
_DISPLAYS = (ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Starred, ast.keyword)


class ValueObjectUses:
    """Answer whether each use of a value object is one the command understands.

    A field can take its type through any expression, so a use counts as a
    possible field type unless the source shows otherwise.
    """

    def __init__(self, classes: ProjectClasses) -> None:
        self.classes = classes

    def unread(self, ref: ClassRef) -> str | None:
        """Return the file and line of a use that can give a field its type, or ``None``."""
        names = self._names(ref)
        for module in self._modules(names):
            uses = [*self._values(module, ref, names), *self._types(module, ref, names)]
            if uses:
                line = min(uses)
                return f"{module.source.path.name}:{line}"
        return None

    def _modules(self, names: set[str]) -> Iterator[ModuleContext]:
        """Yield each module whose text holds one of ``names``."""
        pattern = re.compile(rf"\b(?:{'|'.join(map(re.escape, sorted(names)))})\b")
        for source in self.classes.sources():
            if pattern.search(source.text):
                yield self.classes.module(source)

    def _names(self, ref: ClassRef) -> set[str]:
        """Return the name of ``ref`` and each name that an import or an assignment gives it."""
        names = {ref.name}
        while True:
            found = {
                name
                for module in self._modules(names)
                for node in ast.walk(module.source.tree)
                for name in _aliases(module, node, names)
            }
            if found <= names:
                return names
            names |= found

    # --- names in expressions ---------------------------------------------

    def _values(
        self, module: ModuleContext, ref: ClassRef, names: set[str]
    ) -> Iterator[int]:
        for node in ast.walk(module.source.tree):
            if (
                isinstance(node, (ast.Name, ast.Attribute))
                and isinstance(node.ctx, ast.Load)
                and last_name(node) in names
                and self._means(module, node, _statement(module, node), ref, names)
                and not self._understood(module, node, ref)
            ):
                yield node.lineno

    def _means(
        self,
        module: ModuleContext,
        node: ast.expr,
        at: ast.stmt,
        ref: ClassRef,
        names: set[str],
    ) -> bool:
        """Return whether ``node`` names ``ref`` or can name it."""
        found = self.classes.resolve(module, node, at)
        if found is not None:
            return found == ref
        parts = dotted(node)
        if len(parts) > 1:
            return not module.scope.is_local(parts[0], node) and (
                module.scope.module_of(parts[0])[0] is not None
            )
        bound = module.scope.bindings(parts[0], node)
        if not bound:
            return bool(module.scope.star_imports) and not module.scope.is_local(
                parts[0], node
            )
        return any(
            isinstance(each, ast.ClassDef) or any(_aliases(module, each, names))
            for each in bound
        ) or any(
            alias.name in names
            for each in bound
            if isinstance(each, ast.ImportFrom)
            for alias in each.names
        )

    def _understood(self, module: ModuleContext, node: ast.expr, ref: ClassRef) -> bool:
        """Return whether the use at ``node`` gives no field a type unseen."""
        if self._in_annotation(module, node) or self._in_unstored_class(module, node):
            return True
        parents = module.source.parents
        child: ast.AST = node
        parent = parents[child]
        while isinstance(parent, _DISPLAYS):
            child, parent = parent, parents[parent]
        if isinstance(parent, ast.Call):
            return parent.func is child or self._read_only_call(
                module, parent, node, ref
            )
        if isinstance(parent, ast.ClassDef):
            holder = ClassRef(module, parent)
            return (
                isinstance(child, ast.keyword) or ref in self.classes.bases(holder)[0]
            )
        if isinstance(parent, ast.Assign):
            return child is node and bool(_alias_of(module, parent))
        return isinstance(
            parent, (ast.Attribute, ast.Compare, ast.Expr, ast.MatchClass)
        )

    def _in_annotation(self, module: ModuleContext, node: ast.expr) -> bool:
        """Return whether ``node`` is in an annotation. :meth:`_types` reads those of fields."""
        parents = module.source.parents
        child: ast.AST = node
        parent = parents.get(child)
        while parent is not None:
            if isinstance(parent, ast.arg):
                return True
            if isinstance(parent, FUNCTIONS[:2]):
                return child is parent.returns
            if isinstance(parent, ast.stmt):
                return isinstance(parent, ast.AnnAssign) and child is parent.annotation
            child, parent = parent, parents.get(parent)
        return False

    def _in_unstored_class(self, module: ModuleContext, node: ast.expr) -> bool:
        """Return whether ``node`` is in the body of an element that no database stores."""
        holder = module.source.parents.get(_statement(module, node))
        if not isinstance(holder, ast.ClassDef):
            return False
        return self._unstored(ClassRef(module, holder))

    def _unstored(self, holder: ClassRef) -> bool:
        kind = self.classes.kind(holder)
        return kind is not None and kind not in STORED_KINDS

    def _read_only_call(
        self, module: ModuleContext, call: ast.Call, node: ast.expr, ref: ClassRef
    ) -> bool:
        """Return whether ``call`` takes the class with no unseen field type as its result."""
        kind = resolve_field(module, call.func)
        if kind == "ValueObject":
            # ``StoredPlaces`` finds the field of a call that names the class.
            named = [*call.args, *(keyword.value for keyword in call.keywords)]
            at = _statement(module, call)
            return node in named and self.classes.resolve(module, node, at) == ref
        if kind is not None:
            return True
        parts = dotted(call.func)
        if len(parts) > 1 and parts[-1] in _REGISTERING:
            return True
        path = module.scope.import_path(call.func, call)
        if path is not None:
            return path.split(".")[0] in _READING_PACKAGES or path in _READING_FUNCTIONS
        return (
            len(parts) == 1
            and parts[0] in _READING_BUILTINS
            and not module.scope.bindings(parts[0], call)
        )

    # --- the annotations of fields ------------------------------------------

    def _types(
        self, module: ModuleContext, ref: ClassRef, names: set[str]
    ) -> Iterator[int]:
        """Yield the line of each field annotation that holds the class in a form the command does not read."""
        for cls in ast.walk(module.source.tree):
            if not isinstance(cls, ast.ClassDef) or self._unstored(
                ClassRef(module, cls)
            ):
                continue
            for statement, _ in class_bindings(cls):
                if (
                    isinstance(statement, ast.AnnAssign)
                    and plain_annotation(statement.annotation) is None
                    and any(
                        self._means(module, each, statement, ref, names)
                        for each in _open_names(statement.annotation)
                        if last_name(each) in names
                    )
                ):
                    yield statement.lineno


def _open_names(annotation: ast.expr) -> Iterator[ast.expr]:
    """Yield each name of ``annotation`` outside a type that is stored as one value."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        held = quoted_expression(annotation.value)
        if held is not None:
            yield from _open_names(held)
        return
    if isinstance(annotation, (ast.Name, ast.Attribute)):
        yield annotation
        return
    if (
        isinstance(annotation, ast.Subscript)
        and last_name(annotation.value).lower() in _ONE_VALUE
    ):
        return
    for child in ast.iter_child_nodes(annotation):
        if isinstance(child, ast.expr):
            yield from _open_names(child)


def _aliases(module: ModuleContext, node: ast.AST, names: set[str]) -> Iterator[str]:
    """Yield each other name that ``node`` binds to a class called one of ``names``."""
    if isinstance(node, ast.ImportFrom):
        for alias in node.names:
            if alias.name in names and alias.asname:
                yield alias.asname
    elif isinstance(node, ast.Assign):
        value = _alias_of(module, node)
        if value is not None and last_name(value) in names:
            yield from (each.id for each in node.targets if isinstance(each, ast.Name))


def _alias_of(module: ModuleContext, statement: ast.Assign) -> ast.expr | None:
    """Return the name that a module-level ``Home = Address`` gives another name."""
    if (
        module.source.parents.get(statement) is module.source.tree
        and all(isinstance(target, ast.Name) for target in statement.targets)
        and isinstance(statement.value, (ast.Name, ast.Attribute))
    ):
        return statement.value
    return None


def _statement(module: ModuleContext, node: ast.AST) -> ast.stmt:
    """Return the innermost statement that holds ``node``."""
    while not isinstance(node, ast.stmt):
        node = module.source.parents[node]
    return node
