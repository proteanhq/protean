"""Plain aliases that a domain's fields use as their types.

A plain alias is a module-level assignment of a type, such as
``CustomerId = str`` or ``CustomerId: TypeAlias = str``. Python replaces the name
with its value, so the IR cannot record it. A ``type`` statement keeps the name.

:class:`PlainAliasFinder` reads the annotation from source, because the live
annotation no longer holds the alias. It then judges the alias by its live value
and writes the change that keeps the name.

Internal API. Nothing here is re-exported from ``protean`` or ``protean.ir``.
"""

from __future__ import annotations

import ast
import builtins
import copy
import inspect
import sys
import typing
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args, get_origin, override

from pydantic import BaseModel

from protean.fields.base import _FieldBase
from protean.fields.legal_types import _SCALARS, _shown, _split_none
from protean.fields.spec import FieldSpec, _FieldDeclaration, replaces_only_default
from protean.ir.analysis.element_index import _STATEMENT_NODES
from protean.ir.analysis.source_provider import _package_root_dir
from protean.ir.analysis.symbols import (
    SymbolResolver,
    _dotted_parts,
    _nodes_in_scope,
    _parameter_names,
    names_bound_by,
)
from protean.utils import folders

if TYPE_CHECKING:
    from protean.domain import Domain
    from protean.ir.analysis.element_index import ClassEntry, ElementIndex
    from protean.ir.analysis.source_provider import SourceProvider

type _Scope = ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef

_COLLECTIONS = (list, set, dict)
_PLAIN_CLASSES = (*_SCALARS, *_COLLECTIONS)
_MISSING = object()


@dataclass(frozen=True, slots=True)
class PlainAlias:
    """A plain alias and the module that assigns it."""

    name: str
    module: str
    #: The ``type`` statement that declares the same type and keeps the name.
    type_statement: str


@dataclass(frozen=True, slots=True)
class FieldAliases:
    """The plain aliases of one field and the change that gives its type a name."""

    #: In source order.
    aliases: tuple[PlainAlias, ...]
    #: The ``type`` statements to write.
    type_statements: tuple[str, ...]
    #: The class whose field declaration must change too, or ``None``.
    owner: str | None = None
    #: The new declaration of the field in ``owner``.
    declaration: str | None = None


@dataclass(frozen=True, slots=True)
class _Declared:
    """The class that declares a field's type, and the annotation it writes."""

    klass: type
    entry: ClassEntry
    annotation: ast.expr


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
        # Module name -> the classes and functions around each class.
        self._scopes: dict[str, dict[ast.ClassDef, tuple[_Scope, ...]]] = {}

    def aliases_of(self, cls: type, field_name: str) -> FieldAliases | None:
        """Return the reportable plain aliases in a field's annotation.

        A plain alias is reportable only when a module in the domain's folder assigns
        it, its value holds only simple types and collections apart from ``dict``
        keys, and no class body or function hides its name. An inherited field is
        read in the class that declares it. The result is ``None`` when the
        annotation uses no such alias or the source of that class cannot be read.
        """
        try:
            return self._read(cls, field_name)
        except (RecursionError, MemoryError):
            # A long union or a deeply nested module can exhaust the interpreter.
            return None

    def _read(self, cls: type, field_name: str) -> FieldAliases | None:
        declared = self._declared(cls, field_name)
        if declared is None:
            return None
        module = declared.entry.module
        used: dict[tuple[str, ...], PlainAlias] = {}
        for parts in self._type_names(module, declared.annotation):
            alias = self._find(module, parts)
            if alias is not None and not self._is_shadowed(declared.entry, parts[0]):
                used[tuple(parts)] = alias
        if not used:
            return None
        return self._with_fix(declared, field_name, used)

    def _with_fix(
        self,
        declared: _Declared,
        field_name: str,
        used: Mapping[tuple[str, ...], PlainAlias],
    ) -> FieldAliases:
        """Return the aliases with the change that Protean accepts for the field.

        Protean takes a ``type`` statement only in some positions of an
        annotation, and on a mixin only beside ``field()``. A ``FieldSpec``,
        such as ``FieldSpec(str)``, accepts the returned statements in any position,
        because none of them holds a ``field()`` call.
        """
        # One alias can be written under two names, such as after a rename.
        aliases = tuple(dict.fromkeys(used.values()))
        statements = tuple(alias.type_statement for alias in aliases)
        klass, module = declared.klass, declared.entry.module
        if _sets_field_function(klass, field_name):
            return FieldAliases(aliases, statements)

        annotation = declared.annotation
        fits = self._takes_type_statements(module, annotation, used)
        if not fits:
            whole = _InlineAliases(used).visit(annotation)
            name = self._free_name(declared.entry, field_name, whole)
            statements = (f"type {name} = {ast.unparse(whole)}",)
            annotation = ast.Name(name)
        on_mixin = not issubclass(klass, BaseModel) and not isinstance(
            vars(klass).get(field_name), _FieldDeclaration
        )
        if fits and not on_mixin:
            return FieldAliases(aliases, statements)

        value = _value_in(declared.entry.node, field_name)
        default = "" if value is None else ast.unparse(value)
        if on_mixin:
            default = f"field(default={default})" if default else "field()"
        declaration = f"{field_name}: {ast.unparse(annotation)}"
        if default:
            declaration += f" = {default}"
        return FieldAliases(aliases, statements, klass.__name__, declaration)

    def _declared(self, cls: type, field_name: str) -> _Declared | None:
        """Return the declaration that gives the field its type.

        The result is ``None`` when a class sets the type in a form the walk
        cannot read: no source, a statement such as ``if``, or a ``FieldSpec``
        with no annotation.
        """
        typed = (k for k in cls.__mro__ if not replaces_only_default(k, field_name))
        for klass in typed:
            entry = self._class_entry(klass)
            if entry is None:
                if field_name in inspect.get_annotations(klass) or _sets_field_function(
                    klass, field_name
                ):
                    return None
                continue
            annotated = _annotations_of(field_name, entry.node)
            if annotated:
                last = annotated[-1]
                if not any(last is statement for statement in entry.node.body):
                    return None
                annotation = _Unquote().visit(copy.deepcopy(last.annotation))
                return _Declared(klass, entry, annotation)
            if any(
                field_name in names_bound_by(statement) for statement in entry.node.body
            ) and _sets_field_function(klass, field_name):
                return None
        return None

    def _class_entry(self, klass: type) -> ClassEntry | None:
        """Return the source of a class, or ``None`` when it is not certain.

        It is not certain when one scope of the module defines two classes with
        the class's name.
        """
        entry = self._index.element_class_entry(klass)
        if entry is None:
            return None
        path = self._path_of(entry.module, entry.node)
        same = [
            node
            for node in self._class_scopes(entry.module)
            if node.name == entry.node.name
            and self._path_of(entry.module, node) == path
        ]
        # The index holds the first definition, and the live class can be another.
        return entry if len(same) == 1 else None

    def _path_of(self, module: str, node: ast.ClassDef) -> list[str]:
        return [scope.name for scope in self._class_scopes(module)[node]]

    def _class_scopes(self, module: str) -> dict[ast.ClassDef, tuple[_Scope, ...]]:
        if module not in self._scopes:
            tree = self._provider.tree(module)
            self._scopes[module] = _scopes_in(tree) if tree is not None else {}
        return self._scopes[module]

    def _is_shadowed(self, entry: ClassEntry, name: str) -> bool:
        """Return whether the class body or an enclosing function binds ``name``."""
        around = self._class_scopes(entry.module)[entry.node]
        functions = [scope for scope in around if not isinstance(scope, ast.ClassDef)]
        return any(_scope_binds(scope, name) for scope in (entry.node, *functions))

    def _type_names(self, module: str, node: ast.AST) -> Iterator[list[str]]:
        """Yield the dotted parts of each name in type position, in source order.

        The walk leaves out a ``dict`` key, the contents of ``Literal``, the
        metadata of ``Annotated`` and the arguments of a call such as ``FieldSpec(str)``.
        """
        if isinstance(node, ast.Subscript):
            for item in self._type_arguments(module, node):
                yield from self._type_names(module, item)
        elif isinstance(node, (ast.Name, ast.Attribute)):
            parts = _dotted_parts(node)
            if parts is not None:
                yield parts
        elif not isinstance(node, ast.Call):
            for child in ast.iter_child_nodes(node):
                yield from self._type_names(module, child)

    def _type_arguments(self, module: str, node: ast.Subscript) -> list[ast.expr]:
        items = _slice_items(node)
        head = _live_head(module, node.value)
        if head is _MISSING:
            # The first argument could be a ``dict`` key.
            return []
        head = get_origin(head) or head
        if head is dict:
            return items[1:]
        if head is typing.Annotated:
            return items[:1]
        return [] if head is typing.Literal else items

    def _takes_type_statements(
        self,
        module: str,
        annotation: ast.expr,
        used: Mapping[tuple[str, ...], PlainAlias],
    ) -> bool:
        """Return whether the field stays legal when each alias is a ``type`` statement.

        The legal positions are the whole type, a collection item and a ``dict``
        value. ``| None`` is legal only around the whole type.
        """
        members = {
            ast.dump(member): member for member in _union_members(module, annotation)
        }
        if len(members) != 1:
            return False
        (member,) = members.values()
        if not isinstance(member, ast.Subscript):
            return True
        *keys, item = _slice_items(member)
        held = [] if _alias_at(item, used) is not None else [item]
        return not any(
            _alias_at(node, used) is not None
            for part in (*keys, *held)
            for node in ast.walk(part)
        )

    def _free_name(
        self, entry: ClassEntry, field_name: str, annotation: ast.expr
    ) -> str:
        """Return a name for ``annotation``, made from the field's name.

        The name differs from each name in the annotation, each name a top-level
        statement of the module binds, each name the loaded module holds, and each
        name that the class or a class or function around it binds.
        """
        module = entry.module
        scopes = (entry.node, *self._class_scopes(module)[entry.node])
        taken = {node.id for node in ast.walk(annotation) if isinstance(node, ast.Name)}
        taken.update(self._last_bindings(module))
        # A ``*`` import binds names that the source does not list.
        taken.update(vars(sys.modules[module]))
        name = "".join(part[:1].upper() + part[1:] for part in field_name.split("_"))
        while name in taken or any(_scope_binds(scope, name) for scope in scopes):
            name += "Type"
        return name

    def _find(self, module: str, parts: list[str]) -> PlainAlias | None:
        """Follow a dotted name through imports to the reportable alias it names."""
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
                return self._alias(module, name, statement) if len(parts) == 1 else None
            if name not in names_bound_by(statement):
                # A ``*`` import binds the name, and the rule does not follow it.
                return None
            module, imported = self._import_target(module, statement, name)
            parts = [*imported, *parts[1:]]
        return None

    def _alias(self, module: str, name: str, statement: ast.stmt) -> PlainAlias | None:
        value = _assigned_type(module, name, statement)
        if (
            value is None
            or not self._is_in_domain(module)
            or not _is_plain(_live(module, [name]))
        ):
            return None
        return PlainAlias(name, module, f"type {name} = {ast.unparse(value)}")

    def _last_bindings(self, module: str) -> dict[str, ast.stmt]:
        if module not in self._bindings:
            tree = self._provider.tree(module)
            self._bindings[module] = {
                name: statement
                for statement in (tree.body if tree is not None else [])
                for name in (
                    *names_bound_by(statement),
                    *self._star_names(module, statement),
                )
            }
        return self._bindings[module]

    def _star_names(self, module: str, statement: ast.stmt) -> set[str]:
        """Return the names that the ``*`` imports in a statement bind.

        A module that is not loaded gives no names, because its import did not run.
        """
        names: set[str] = set()
        for node in _nodes_in_scope(statement):
            if isinstance(node, ast.ImportFrom) and node.names[0].name == "*":
                source, _ = self._import_target(module, node, "*")
                held = getattr(sys.modules.get(source), "__dict__", {})
                public = [name for name in held if not name.startswith("_")]
                names.update(held.get("__all__", public))
        return names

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


class _Unquote(ast.NodeTransformer):
    """Replace each quoted type with the expression it holds."""

    @override
    def visit_Constant(self, node: ast.Constant) -> ast.expr:
        if not isinstance(node.value, str):
            return node
        try:
            expression = ast.parse(node.value.strip(), mode="eval").body
        except (SyntaxError, ValueError):
            # The text is not a type. ``ast.parse`` raises ``ValueError`` for a
            # character it cannot encode.
            return node
        unquoted: ast.expr = self.visit(expression)
        return unquoted


class _InlineAliases(ast.NodeTransformer):
    """Replace each plain alias with the type it holds."""

    def __init__(self, used: Mapping[tuple[str, ...], PlainAlias]) -> None:
        self._used = used

    @override
    def visit(self, node: ast.AST) -> Any:
        alias = _alias_at(node, self._used)
        if alias is None:
            return self.generic_visit(node)
        value = _live(alias.module, [alias.name])
        return ast.parse(_shown(value), mode="eval").body


def _alias_at(
    node: ast.AST, used: Mapping[tuple[str, ...], PlainAlias]
) -> PlainAlias | None:
    parts = _dotted_parts(node) if isinstance(node, ast.expr) else None
    return used.get(tuple(parts)) if parts is not None else None


def _live(module: str, parts: list[str]) -> Any:
    """Return the value a dotted name has in a loaded module, or ``_MISSING``.

    The lookup reads each ``__dict__``, so it never calls a module's
    ``__getattr__``, which can raise any error.
    """
    value: Any = sys.modules.get(module)
    for part in parts:
        value = getattr(value, "__dict__", {}).get(part, _MISSING)
    return value


def _live_head(module: str, node: ast.expr) -> Any:
    """Return the value of a name such as ``Dict``, or ``_MISSING``.

    A name that the module does not hold at run time, such as an import under
    ``TYPE_CHECKING``, is read as the builtin or ``typing`` name it spells.
    """
    parts = _dotted_parts(node)
    if parts is None:
        return _MISSING
    value = _live(module, parts)
    if value is _MISSING:
        value = {**vars(typing), **vars(builtins)}.get(parts[-1], _MISSING)
    return value


def _slice_items(node: ast.Subscript) -> list[ast.expr]:
    return node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]


def _union_members(module: str, node: ast.expr) -> list[ast.expr]:
    """Return the members of a written union other than ``None``."""
    if isinstance(node, ast.BinOp):
        parts = [node.left, node.right]
    elif isinstance(node, ast.Subscript) and _is_union(_live_head(module, node.value)):
        parts = _slice_items(node)
    elif isinstance(node, ast.Constant) and node.value is None:
        return []
    else:
        return [node]
    return [member for part in parts for member in _union_members(module, part)]


def _is_union(head: Any) -> bool:
    return head is typing.Union or head is typing.Optional


def _annotations_of(field_name: str, node: ast.ClassDef) -> list[ast.AnnAssign]:
    """Return the statements in the class body that annotate the field, at any depth."""
    return [
        inner
        for statement in node.body
        for inner in _nodes_in_scope(statement)
        if isinstance(inner, ast.AnnAssign)
        and isinstance(inner.target, ast.Name)
        and inner.target.id == field_name
    ]


def _value_in(node: ast.ClassDef, field_name: str) -> ast.expr | None:
    """Return the last value a direct statement of the class body assigns to the field.

    An assignment inside another statement, such as ``if``, does not count.
    """
    values = [
        statement.value
        for statement in node.body
        if isinstance(statement, (ast.Assign, ast.AnnAssign))
        and field_name in names_bound_by(statement)
    ]
    return values[-1] if values else None


def _sets_field_function(klass: type, field_name: str) -> bool:
    """Return whether the class holds a field descriptor or its own assigned ``FieldSpec`` under the name.

    A class for which ``replaces_only_default`` is true can also give ``True``,
    because it holds its own copy of the inherited spec.
    """
    if isinstance(vars(klass).get(field_name), (_FieldBase, FieldSpec)):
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


def _assigned_type(module: str, name: str, statement: ast.stmt) -> ast.expr | None:
    """Return the value of ``name = ...`` or ``name: TypeAlias = ...``."""
    if isinstance(statement, ast.Assign):
        targets = statement.targets
    elif (
        isinstance(statement, ast.AnnAssign)
        and _live_head(module, statement.annotation) is typing.TypeAlias
    ):
        targets = [statement.target]
    else:
        return None
    named = any(isinstance(t, ast.Name) and t.id == name for t in targets)
    return statement.value if named else None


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


def _scope_binds(scope: _Scope, name: str) -> bool:
    if any(getattr(p, "name", None) == name for p in scope.type_params):
        return True
    if not isinstance(scope, ast.ClassDef) and name in _parameter_names(scope):
        return True
    return any(name in names_bound_by(statement) for statement in scope.body)


def _scopes_in(tree: ast.Module) -> dict[ast.ClassDef, tuple[_Scope, ...]]:
    """Map each class in a module to the classes and functions around it, outermost first."""
    found: dict[ast.ClassDef, tuple[_Scope, ...]] = {}
    pending: list[tuple[ast.AST, tuple[_Scope, ...]]] = [(tree, ())]
    while pending:
        node, around = pending.pop()
        if isinstance(node, ast.ClassDef):
            found[node] = around
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            around = (*around, node)
        pending.extend(
            (child, around)
            for child in ast.iter_child_nodes(node)
            if isinstance(child, _STATEMENT_NODES)
        )
    return found
