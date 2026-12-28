"""Find the declared fields of event-sourced aggregates that replay leaves at a refused ``None``."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from protean.upgrade_rewrite.classes import ClassRef, is_false
from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog, Role
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.field_values import FieldValue
from protean.upgrade_rewrite.scope import FUNCTIONS

# The factories that Protean runs for a blank event-sourced aggregate.
_RUN_FACTORIES = {"dict", "list", "set"}
_TIME_OPTIONS = ("auto_now", "auto_now_add")


def unapplied_fields(catalog: FieldCatalog) -> dict[Path, list[CatalogField]]:
    """Return the fields that no ``@apply`` method sets and replay leaves at a refused ``None``.

    The key is the file that declares the fields. A field that several aggregates inherit is listed once.
    """
    found: dict[ast.stmt, CatalogField] = {}
    for ref in catalog.holders:
        if _event_sourced(catalog, ref):
            for declared in _unapplied(catalog, ref):
                found.setdefault(declared.statement, declared)
    by_file: dict[Path, list[CatalogField]] = {}
    for declared in found.values():
        path = declared.holder.module.source.path.resolve()
        by_file.setdefault(path, []).append(declared)
    return by_file


def _event_sourced(catalog: FieldCatalog, ref: ClassRef) -> bool:
    """Return whether ``ref`` is a concrete event-sourced aggregate whose bases are all readable."""
    classes = catalog.classes
    elements = classes.elements(ref.module)
    option = elements.option(ref.cls, "event_sourced")
    if option is None:
        option = elements.option(ref.cls, "is_event_sourced")
    return (
        isinstance(option, ast.Constant)
        and option.value is True
        and classes.kind(ref) == "Aggregate"
        and not classes.abstract(ref)
        and classes.extends_only_protean(ref)
    )


def _unapplied(catalog: FieldCatalog, ref: ClassRef) -> Iterator[CatalogField]:
    applied = {
        name
        for each in [ref, *catalog.classes.ancestors(ref)]
        for method in _apply_methods(catalog, each)
        for name in _assigned(method)
    }
    for declared in catalog.fields(ref).values():
        names = {declared.name}
        if declared.role is Role.REFERENCE:
            names.add(catalog.link(declared) or declared.name)
        if names.isdisjoint(applied) and _starts_unset(declared):
            yield declared


# --- the ``@apply`` methods ----------------------------------------------------


def _apply_methods(
    catalog: FieldCatalog, ref: ClassRef
) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Yield the methods of ``ref`` that Protean's ``apply`` decorates."""
    for statement in ref.cls.body:
        if isinstance(statement, FUNCTIONS[:2]) and any(
            _is_apply(catalog, ref, decorator, statement)
            for decorator in statement.decorator_list
        ):
            yield statement


def _is_apply(
    catalog: FieldCatalog, ref: ClassRef, decorator: ast.expr, at: ast.stmt
) -> bool:
    if not isinstance(decorator, (ast.Name, ast.Attribute)):
        return False
    paths = [
        binding.external.split(".")
        for binding in catalog.classes.fields.bindings(ref.module, decorator, at)
    ]
    return any(path[0] == "protean" and path[-1] == "apply" for path in paths)


def _assigned(method: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[str]:
    """Yield each attribute that ``method`` sets on its first parameter."""
    parameters = [*method.args.posonlyargs, *method.args.args]
    if not parameters:
        return
    receiver = parameters[0].arg
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and _names(node.value, receiver)
            and not _only_annotated(method, node)
        ):
            yield node.attr
        elif (
            isinstance(node, ast.Call)
            and _names(node.func, "setattr")
            and len(node.args) == 3
            and _names(node.args[0], receiver)
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            yield node.args[1].value


def _names(expression: ast.expr, name: str) -> bool:
    return isinstance(expression, ast.Name) and expression.id == name


def _only_annotated(method: ast.AST, target: ast.Attribute) -> bool:
    """Return whether ``target`` is annotated in ``method`` and takes no value there."""
    return any(
        isinstance(node, ast.AnnAssign) and node.target is target and node.value is None
        for node in ast.walk(method)
    )


# --- the value before the first event --------------------------------------------


def _starts_unset(declared: CatalogField) -> bool:
    """Return whether a blank aggregate holds ``None`` in a field that refuses ``None``."""
    # A list of children starts empty, and ``HasOne`` accepts ``None`` when it is required.
    if declared.role is Role.CHILDREN or (declared.old and declared.role is Role.CHILD):
        return False
    if declared.old:
        return _old_starts_unset(declared)
    shape = declared.shape
    if shape is None or not shape.settled:
        return False
    return not shape.accepts_none and _new_starts_unset(declared)


def _old_starts_unset(declared: CatalogField) -> bool:
    value = declared.value
    assert value is not None
    arguments = declared.arguments
    written = len(value.call.args) + len(value.call.keywords)
    if len(arguments) != written or any(_on(arguments, o) for o in _TIME_OPTIONS):
        return False
    if value.kind == "Auto" or _is_true(arguments.get("identifier")):
        return True
    factory = arguments.get("default_factory")
    if factory is not None and not is_false(factory):
        return not _run_factory(factory)
    if "default" in arguments:
        return _is_function(value, arguments["default"])
    return _is_true(arguments.get("required"))


def _new_starts_unset(declared: CatalogField) -> bool:
    """Return whether a new-form field that refuses ``None`` has no value to start with."""
    assert isinstance(declared.statement, ast.AnnAssign)
    value = declared.value
    if value is None:
        return declared.statement.value is None
    if value.kind != "field":
        return value.kind == "auto"
    keywords = {keyword.arg: keyword.value for keyword in value.call.keywords}
    if None in keywords:
        return False
    if _is_true(keywords.get("identifier")):
        return True
    factory = keywords.get("default_factory")
    if factory is not None:
        return not _run_factory(factory)
    return "default" not in keywords


def _on(arguments: dict[str, ast.expr], name: str) -> bool:
    return name in arguments and not is_false(arguments[name])


def _is_true(expression: ast.expr | None) -> bool:
    return isinstance(expression, ast.Constant) and expression.value is True


def _run_factory(factory: ast.expr) -> bool:
    return isinstance(factory, ast.Name) and factory.id in _RUN_FACTORIES


def _is_function(value: FieldValue, default: ast.expr) -> bool:
    """Return whether an old ``default=`` is a function other than ``list``, ``set`` or ``dict``.

    A default that the source does not settle gives ``False``.
    """
    found = DefaultSorter(value.module).sort(default, None)
    if found is None or not found[1] or _run_factory(default):
        return False
    # The sorter gives a list or a dict display a ``lambda`` of its own.
    return isinstance(default, ast.Lambda) or not found[0].startswith("lambda")
