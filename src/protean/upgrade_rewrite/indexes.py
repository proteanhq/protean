"""Read which field names the ``indexes`` options of a class hold."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from dataclasses import dataclass

from protean.core.index import Index
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses
from protean.upgrade_rewrite.field_types import single_top_level_bindings
from protean.upgrade_rewrite.scope import class_bindings, dotted

# The dotted paths that reach ``Index.from_sql``.
_RAW_PATHS = frozenset({"protean.Index.from_sql", f"{Index.__module__}.Index.from_sql"})


@dataclass(frozen=True)
class _Sought:
    """The field that a search of the indexes looks for."""

    name: str
    # The names that raw SQL can give the column.
    columns: frozenset[str]
    # Leave out the ``include`` and ``where`` of an index.
    keys_only: bool


def indexed(
    classes: ProjectClasses, holder: ClassRef, name: str, *, keys_only: bool = True
) -> bool | None:
    """Return whether an index names the field ``name``, or ``None`` when one may.

    The indexes of ``holder`` and of each project class that extends it count, and so
    do the raw indexes of their database models. With ``keys_only=False``, so do the ``include`` and ``where`` of an index.
    """
    family = [holder, *classes.descendants(holder)]
    models = [model for ref in family for model in classes.models(ref)]
    sought = _Sought(name, frozenset({name, *_stored_name(holder, name)}), keys_only)
    return _any_mention(
        _index_mentions(module, trusted, value, sought, frozenset())
        for each in [*family, *models]
        for module, trusted, value in _index_values(classes, each)
    )


def _stored_name(holder: ClassRef, name: str) -> Iterable[str]:
    """Yield the literal ``referenced_as`` of the field ``name``."""
    for statement, names in class_bindings(holder.cls):
        value = getattr(statement, "value", None)
        if name in names and isinstance(value, ast.Call):
            stated = {k.arg: k.value for k in value.keywords}.get("referenced_as")
            if isinstance(stated, ast.Constant) and isinstance(stated.value, str):
                yield stated.value


def _sql_mentions(call: ast.Call, names: frozenset[str]) -> bool | None:
    """Return ``False`` when the literal SQL of ``call`` holds none of ``names``, else ``None``."""
    texts = [*call.args, *(keyword.value for keyword in call.keywords)]
    if not all(isinstance(t, ast.Constant) and isinstance(t.value, str) for t in texts):
        return None
    words = "|".join(map(re.escape, sorted(names)))
    pattern = re.compile(rf"\b(?:{words})\b", re.IGNORECASE)
    held = any(pattern.search(ast.literal_eval(text)) for text in texts)
    return None if held else False


def _index_values(
    classes: ProjectClasses, ref: ClassRef
) -> Iterable[tuple[ModuleContext, frozenset[str], ast.expr]]:
    """Yield each ``indexes`` value of a class, with its module and the names bound once there."""
    values = [(ref.module, k) for k in ref.cls.keywords]
    for form in classes.elements(ref.module).declarations(ref.cls):
        source = form.source or ref.module.source
        values.extend((classes.module(source), option) for option in form.options)
    found = [(module, k.value) for module, k in values if k.arg == "indexes"]
    found.extend((ref.module, value) for value in _meta_indexes(ref.cls))
    for module, value in found:
        yield module, single_top_level_bindings(module.source, module.project), value


def index_entries(
    module: ModuleContext, value: ast.expr
) -> tuple[ast.expr, list[ast.expr] | None]:
    """Return the expression an ``indexes`` option holds, and its entries.

    A module name bound once gives the value it holds. The entries are ``None``
    when the expression is not a list or tuple literal, or when it unpacks one.
    """
    if isinstance(value, ast.Name):
        trusted = single_top_level_bindings(module.source, module.project)
        value = _index_binding(module, trusted, value.id) or value
    if not isinstance(value, (ast.List, ast.Tuple)) or any(
        isinstance(entry, ast.Starred) for entry in value.elts
    ):
        return value, None
    return value, value.elts


def is_raw(module: ModuleContext, entry: ast.expr) -> bool:
    """Return whether ``entry`` calls ``from_sql`` on the ``Index`` that ``module`` imports from Protean."""
    return (
        isinstance(entry, ast.Call)
        and module.scope.import_path(entry.func, entry) in _RAW_PATHS
    )


def _meta_indexes(cls: ast.ClassDef) -> list[ast.expr]:
    """Return index options declared on a legacy nested ``Meta`` class."""
    meta = next(
        (
            statement
            for statement in cls.body
            if isinstance(statement, ast.ClassDef) and statement.name == "Meta"
        ),
        None,
    )
    if meta is None:
        return []
    return [
        value for option in meta.body if (value := _indexes_value(option)) is not None
    ]


def _indexes_value(option: ast.stmt) -> ast.expr | None:
    """Return the value of an ``indexes`` assignment."""
    if not isinstance(option, (ast.Assign, ast.AnnAssign)):
        return None
    targets = option.targets if isinstance(option, ast.Assign) else [option.target]
    if option.value is None or not any(
        isinstance(target, ast.Name) and target.id == "indexes" for target in targets
    ):
        return None
    return option.value


def _index_mentions(
    module: ModuleContext,
    trusted: frozenset[str],
    expression: ast.expr,
    sought: _Sought,
    seen: frozenset[str],
) -> bool | None:
    """Return whether an ``indexes`` value names the field, or ``None`` when it may."""
    if isinstance(expression, ast.Name):
        if expression.id in seen:
            return None
        value = _index_binding(module, trusted, expression.id)
        if value is None:
            return None
        return _index_mentions(module, trusted, value, sought, seen | {expression.id})
    if isinstance(expression, (ast.List, ast.Tuple, ast.Set)):
        return _any_mention(
            _index_mentions(module, trusted, element, sought, seen)
            for element in expression.elts
        )
    if isinstance(expression, ast.Constant) and expression.value is None:
        return False
    if isinstance(expression, ast.Call) and is_raw(module, expression):
        return _sql_mentions(expression, sought.columns)
    if isinstance(expression, ast.Call) and _name(expression.func) == "Index":
        return _index_call_mentions(expression, sought.name, sought.keys_only)
    return None


def _any_mention(mentions: Iterable[bool | None]) -> bool | None:
    """Return ``True`` when one mention is certain, else ``None`` when one is possible."""
    found = set(mentions)
    if True in found:
        return True
    return None if None in found else False


def _index_call_mentions(
    call: ast.Call, field_name: str, keys_only: bool
) -> bool | None:
    """Return whether an ``Index(...)`` call names ``field_name``, or ``None`` when it may."""
    mentions = [_text_mentions(argument, field_name) for argument in call.args]
    if not keys_only:
        for keyword in call.keywords:
            if keyword.arg is None:
                mentions.append(None)
            elif keyword.arg == "include":
                mentions.append(_text_mentions(keyword.value, field_name))
            elif keyword.arg == "where":
                mentions.append(_predicate_mentions(keyword.value, field_name))
    return _any_mention(mentions)


def _text_mentions(expression: ast.expr, field_name: str) -> bool | None:
    """Return whether a string, or a list or tuple of strings, holds ``field_name``."""
    if isinstance(expression, ast.Constant):
        return expression.value == field_name
    if isinstance(expression, (ast.List, ast.Tuple)):
        return _any_mention(
            _text_mentions(each, field_name) for each in expression.elts
        )
    return None


def _predicate_mentions(expression: ast.expr, field_name: str) -> bool | None:
    """Return whether a ``Q`` predicate filters on ``field_name``, or ``None`` when it may."""
    if isinstance(expression, ast.Constant):
        return False
    if isinstance(expression, ast.UnaryOp):
        return _predicate_mentions(expression.operand, field_name)
    if isinstance(expression, ast.BinOp):
        sides = (expression.left, expression.right)
        return _any_mention(_predicate_mentions(side, field_name) for side in sides)
    if isinstance(expression, ast.Call) and _name(expression.func) == "Q":
        mentions = [_predicate_mentions(each, field_name) for each in expression.args]
        mentions.extend(
            None if each.arg is None else each.arg.split("__")[0] == field_name
            for each in expression.keywords
        )
        return _any_mention(mentions)
    return None


def _index_binding(
    module: ModuleContext, trusted: frozenset[str], name: str
) -> ast.expr | None:
    """Return the value a module name holds when a class header reads it.

    Only a name bound once, by a top-level statement, has a value known from
    source. A list or set read anywhere other than as an ``indexes`` value can
    change in place before the class header reads it.
    """
    if name not in trusted:
        return None
    value = _module_assignment(module, name)
    if isinstance(value, (ast.List, ast.Set)) and _read_outside_indexes(module, name):
        return None
    return value


def _read_outside_indexes(module: ModuleContext, name: str) -> bool:
    for node in ast.walk(module.source.tree):
        if not (
            isinstance(node, ast.Name)
            and node.id == name
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        parent = module.source.parents.get(node)
        if isinstance(parent, ast.keyword) and parent.arg == "indexes":
            continue
        if (
            isinstance(parent, ast.Assign)
            and parent.value is node
            and all(
                isinstance(target, ast.Name) and target.id == "indexes"
                for target in parent.targets
            )
        ):
            continue
        return True
    return False


def _module_assignment(module: ModuleContext, name: str) -> ast.expr | None:
    for statement in reversed(module.source.tree.body):
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in statement.targets
        ):
            return statement.value
        if (
            isinstance(statement, ast.AnnAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == name
        ):
            return statement.value
    return None


def _name(expression: ast.expr) -> str | None:
    parts = dotted(expression)
    return parts[-1] if parts else None
