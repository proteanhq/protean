"""Find the declared fields of event-sourced aggregates that replay leaves at a refused ``None``."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from protean.upgrade_rewrite.classes import ClassRef, is_false
from protean.upgrade_rewrite.field_catalog import CatalogField, FieldCatalog, Role
from protean.upgrade_rewrite.field_defaults import DefaultSorter
from protean.upgrade_rewrite.scope import FUNCTIONS, class_bindings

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
            link = catalog.link(declared)
            if link is None:
                continue
            names.add(link)
        if names.isdisjoint(applied) and _starts_unset(catalog, declared):
            yield declared


# --- the ``@apply`` methods ----------------------------------------------------


def _apply_methods(
    catalog: FieldCatalog, ref: ClassRef
) -> Iterator[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Yield the methods of ``ref`` that Protean's ``apply`` decorates."""
    for statement, _ in class_bindings(ref.cls):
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


def _starts_unset(catalog: FieldCatalog, declared: CatalogField) -> bool:
    """Return whether a blank aggregate holds ``None`` in a field that refuses ``None``.

    An old field with a filled list, set or dict for a default counts, because the
    rewrite gives that default through a function.
    """
    # A list of children starts empty, and ``HasOne`` accepts ``None`` when it is required.
    if declared.role is Role.CHILDREN or (declared.old and declared.role is Role.CHILD):
        return False
    if declared.old:
        return _old_starts_unset(catalog, declared)
    shape = declared.shape
    if shape is None or not shape.settled:
        return False
    return not shape.accepts_none and _new_starts_unset(declared)


def _old_starts_unset(catalog: FieldCatalog, declared: CatalogField) -> bool:
    value = declared.value
    assert value is not None
    arguments = declared.arguments
    written = len(value.call.args) + len(value.call.keywords)
    if len(arguments) != written or any(_on(arguments, o) for o in _TIME_OPTIONS):
        return False
    if _is_true(arguments.get("identifier")):
        return True
    factory = arguments.get("default_factory")
    if factory is not None and not is_false(factory):
        return not _run_factory(factory)
    default = arguments.get("default")
    generated = value.kind == "Auto"
    if default is None or (generated and _is_none(default)):
        return generated or _is_true(arguments.get("required"))
    return _is_function(catalog, declared, default)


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


def _is_none(expression: ast.expr) -> bool:
    return isinstance(expression, ast.Constant) and expression.value is None


def _run_factory(factory: ast.expr) -> bool:
    return isinstance(factory, ast.Name) and factory.id in _RUN_FACTORIES


def _is_function(
    catalog: FieldCatalog, declared: CatalogField, default: ast.expr
) -> bool:
    """Return whether the new form gives ``default`` through a function that replay never runs.

    A default that the source does not settle gives ``False``.
    """
    found = _sorted_default(declared, default)
    if found is not None:
        return found[1] and found[0] not in _RUN_FACTORIES
    value = declared.value
    assert value is not None
    inside = value.module.source is declared.holder.module.source
    at = declared.statement if inside else value.call
    bindings = catalog.classes.fields.bindings(value.module, default, at)
    return bool(bindings) and all(
        isinstance(binding.node, (*FUNCTIONS[:2], ast.ClassDef)) for binding in bindings
    )


def _sorted_default(
    declared: CatalogField, default: ast.expr
) -> tuple[str, bool] | None:
    """Return the text of an old default and whether it is a function, or ``None`` when unsettled."""
    assert declared.value is not None
    return DefaultSorter(declared.value.module).sort(default, None)


def replays_until_rewritten(declared: CatalogField) -> bool:
    """Return whether replay gives the old field a list, set or dict that the new form does not."""
    default = declared.arguments.get("default") if declared.old else None
    if default is None or isinstance(default, ast.Lambda):
        return False
    found = _sorted_default(declared, default)
    return found is not None and found[0].startswith("lambda")
