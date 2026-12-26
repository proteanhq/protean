"""Plain aliases that a domain's fields use as their types.

A plain alias is a module-level assignment of a type, such as
``CustomerId = str`` or ``CustomerId: TypeAlias = str``. Python replaces the name
with its value, so the IR cannot record it. A ``type`` statement keeps the name.

:class:`PlainAliasFinder` reads the annotation from source, because the live
annotation no longer holds the alias. It then judges the alias by its live value.

Internal API. Nothing here is re-exported from ``protean`` or ``protean.ir``.
"""

from __future__ import annotations

import ast
import inspect
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args, get_origin

from protean.fields.base import FieldBase
from protean.fields.legal_types import _SCALARS, _split_none
from protean.fields.spec import FieldSpec
from protean.ir.analysis.source_provider import _package_root_dir
from protean.ir.analysis.symbols import (
    SymbolResolver,
    _dotted_parts,
    _parameter_names,
    names_bound_by,
)
from protean.utils import folders

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.ir.analysis.element_index import ClassEntry, ElementIndex
    from protean.ir.analysis.source_provider import SourceProvider

type _Function = ast.FunctionDef | ast.AsyncFunctionDef

_COLLECTIONS = (list, set, dict)
_PLAIN_CLASSES = (*_SCALARS, *_COLLECTIONS)


@dataclass(frozen=True, slots=True)
class PlainAlias:
    """A plain alias and the module that assigns it."""

    name: str
    module: str
    #: The ``type`` statement that declares the same type and keeps the name.
    type_statement: str


class PlainAliasFinder:
    """Find the domain's own plain aliases in the annotations of its fields.

    Args:
        domain: Domain whose folder an alias must lie in.
        provider: Source provider that ``index`` reads from.
        index: Index that maps an element class to its source.
    """

    def __init__(
        self, domain: Domain, provider: SourceProvider, index: ElementIndex
    ) -> None:
        self._domain = domain
        self._provider = provider
        self._index = index
        self._resolver = SymbolResolver(domain, provider)
        # Module name -> the last top-level statement that binds each name.
        self._bindings: dict[str, dict[str, ast.stmt]] = {}

    def aliases_of(self, cls: type, field_name: str) -> tuple[PlainAlias, ...]:
        """Return the plain aliases in a field's annotation, in source order.

        An inherited field is read in the class that declares it. The result is
        empty when the source of that class cannot be read.
        """
        declared = _declared_annotation(self._index, cls, field_name)
        if declared is None:
            return ()
        entry, annotation = declared
        found: dict[tuple[str, str], PlainAlias] = {}
        for parts in _type_names(annotation):
            alias = self._find(entry.module, parts)
            if (
                alias is not None
                and self._is_in_domain(alias.module)
                and _names_plain_types(alias)
                and not self._is_shadowed(entry, parts[0])
            ):
                found.setdefault((alias.module, alias.name), alias)
        return tuple(found.values())

    def _find(self, module: str, parts: list[str]) -> PlainAlias | None:
        """Follow a dotted name through imports to the plain alias it names."""
        visited: set[tuple[str, str]] = set()
        # A module that is not loaded holds no live value, and locating it could
        # import its package.
        while parts and module in sys.modules:
            name = parts[0]
            statement = self._last_bindings(module).get(name)
            if statement is None or (module, name) in visited:
                # ``from . import types`` names a submodule that no statement binds.
                module, parts = f"{module}.{name}", parts[1:]
                continue
            visited.add((module, name))
            if not isinstance(statement, (ast.Import, ast.ImportFrom)):
                return _as_alias(module, name, statement) if len(parts) == 1 else None
            module, imported = self._import_target(module, statement, name)
            parts = [*imported, *parts[1:]]
        return None

    def _last_bindings(self, module: str) -> dict[str, ast.stmt]:
        if module not in self._bindings:
            tree = self._provider.tree(module)
            self._bindings[module] = {
                name: statement
                for statement in (tree.body if tree is not None else [])
                for name in names_bound_by(statement)
            }
        return self._bindings[module]

    def _import_target(
        self, module: str, statement: ast.Import | ast.ImportFrom, name: str
    ) -> tuple[str, list[str]]:
        """Return the module an import reads for ``name`` and the names to find in it.

        The module is empty for a relative import that goes above the top-level
        package.
        """
        if isinstance(statement, ast.Import):
            # ``import a.b`` binds ``a``, and ``import a.b as c`` binds ``c`` to ``a.b``.
            renamed = [a.name for a in statement.names if a.asname == name]
            return (renamed[-1] if renamed else name), []
        base = (
            self._resolver._resolve_relative(module, statement)
            if statement.level
            else statement.module
        )
        imported = [a.name for a in statement.names if (a.asname or a.name) == name]
        return base or "", imported[-1:]

    def _is_in_domain(self, module: str) -> bool:
        root_path = str(self._domain.root_path or "")
        origin = self._provider.origin(module)
        if not root_path.strip() or origin is None:
            return False
        # Both paths are resolved, or a symlinked checkout would hold no module.
        root = _package_root_dir(Path(root_path)).resolve()
        return folders.contains(root, Path(origin).resolve().parent)

    def _is_shadowed(self, entry: ClassEntry, name: str) -> bool:
        """Return whether the class body or an enclosing function binds ``name``."""
        tree = self._provider.tree(entry.module)
        functions = _enclosing_functions(tree, entry.node) if tree is not None else []
        return any(_scope_binds(scope, name) for scope in (entry.node, *functions))


def _declared_annotation(
    index: ElementIndex, cls: type, field_name: str
) -> tuple[ClassEntry, ast.expr] | None:
    """Return the class that declares the field's type and the written annotation."""
    for klass, entry, statement in _declarations(index, cls, field_name):
        if isinstance(statement, ast.AnnAssign):
            return entry, statement.annotation
        if _sets_field_function(klass, field_name):
            return None
    return None


def _declarations(
    index: ElementIndex, cls: type, field_name: str
) -> Iterator[tuple[type, ClassEntry, ast.stmt]]:
    """Yield the class body statements that declare the field, the winning one first.

    The walk ends at a class that annotates the field and has no readable source.
    """
    for klass in cls.__mro__:
        entry = index.element_class_entry(klass)
        if entry is not None:
            for statement in reversed(entry.node.body):
                if field_name in _declared_names(statement):
                    yield klass, entry, statement
        elif field_name in inspect.get_annotations(klass):
            return


def _declared_names(statement: ast.stmt) -> set[str]:
    # ``names_bound_by`` leaves out an annotation with no value.
    if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
        return {statement.target.id}
    return names_bound_by(statement)


def _sets_field_function(klass: type, field_name: str) -> bool:
    """Return whether the class assigns a field function, such as ``String()``, to the name.

    A plain default gives ``False``, because it keeps the inherited annotation.
    """
    if isinstance(vars(klass).get(field_name), (FieldBase, FieldSpec)):
        return True
    spec = _spec_on(klass, field_name)
    # Protean copies the specs of a base class to its subclasses.
    return (
        spec is not None
        and not spec._from_annotation
        and all(_spec_on(base, field_name) is not spec for base in klass.__mro__[1:])
    )


def _spec_on(klass: type, field_name: str) -> FieldSpec | None:
    specs: dict[str, FieldSpec] = vars(klass).get("__protean_field_meta__", {})
    return specs.get(field_name)


def _type_names(node: ast.AST) -> Iterator[list[str]]:
    """Yield the dotted parts of each name in type position, in source order.

    The walk leaves out a ``dict`` key, the contents of ``Literal`` and the
    metadata of ``Annotated``.
    """
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            yield from _quoted_type_names(node.value)
    elif isinstance(node, ast.Subscript):
        for item in _type_arguments(node):
            yield from _type_names(item)
    elif isinstance(node, (ast.Name, ast.Attribute)):
        parts = _dotted_parts(node)
        if parts is not None:
            yield parts
    else:
        for child in ast.iter_child_nodes(node):
            yield from _type_names(child)


def _quoted_type_names(text: str) -> Iterator[list[str]]:
    try:
        expression = ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return
    yield from _type_names(expression)


def _type_arguments(node: ast.Subscript) -> list[ast.expr]:
    items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    head = _dotted_parts(node.value) or [""]
    match head[-1]:
        case "dict" | "Dict":
            return items[1:]
        case "Annotated":
            return items[:1]
        case "Literal":
            return []
        case _:
            return items


def _as_alias(module: str, name: str, statement: ast.stmt) -> PlainAlias | None:
    if isinstance(statement, ast.Assign):
        targets, value = statement.targets, statement.value
    elif (
        isinstance(statement, ast.AnnAssign)
        and statement.value is not None
        and (_dotted_parts(statement.annotation) or [""])[-1] == "TypeAlias"
    ):
        targets, value = [statement.target], statement.value
    else:
        return None
    if not any(isinstance(t, ast.Name) and t.id == name for t in targets):
        return None
    return PlainAlias(name, module, f"type {name} = {ast.unparse(value)}")


def _names_plain_types(alias: PlainAlias) -> bool:
    return _is_plain(getattr(sys.modules.get(alias.module), alias.name, None))


def _is_plain(value: Any) -> bool:
    """Return whether every class in a type is a simple type or a collection of them.

    ``Any`` counts only inside a collection. The key of a ``dict`` is ignored.
    """
    members, _ = _split_none(value)
    return all(_is_plain_member(member) for member in members)


def _is_plain_member(member: Any) -> bool:
    origin = get_origin(member) or member
    # Identity, because a ``str`` Enum is a subclass of ``str``.
    if not any(origin is plain for plain in _PLAIN_CLASSES):
        return False
    return all(item is Any or _is_plain(item) for item in get_args(member)[-1:])


def _scope_binds(scope: ast.ClassDef | _Function, name: str) -> bool:
    if any(getattr(p, "name", None) == name for p in scope.type_params):
        return True
    if not isinstance(scope, ast.ClassDef) and name in _parameter_names(scope):
        return True
    return any(name in names_bound_by(statement) for statement in scope.body)


def _enclosing_functions(tree: ast.Module, target: ast.ClassDef) -> list[_Function]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(inner is target for inner in ast.walk(node))
    ]
