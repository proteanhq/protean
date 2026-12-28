"""List the database model declarations whose meaning changes and that the command keeps."""

from __future__ import annotations

import ast
from collections.abc import Iterator

from protean.upgrade_rewrite import findings as codes
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef
from protean.upgrade_rewrite.findings import OldForm, old_form
from protean.upgrade_rewrite.model_elements import ModelElements
from protean.upgrade_rewrite.model_text import COLUMN_TYPES, TYPE_WORDS
from protean.upgrade_rewrite.scope import dotted, last_name

_NEEDS_TYPE = (
    "`{name}` renames a field, and a rename needs a database type. Set `database_type` "
    "on `{model}`."
)
_NEEDS_FORM = (
    'Then write `{name} = sa.Column("{stored}")` for an SQL database or '
    '`{name} = "{stored}"` for memory and Elasticsearch.'
)
_RENAMES = (
    "`{name}` now sets the stored name of the field `{name}` to `{stored}`. Delete the "
    "line when it was not meant as a rename."
)
_MISSING_CLASS = (
    "Set `database_model_class` on `{name}` to the model class of the adapter, such as "
    "`MemoryModel` for a class that delegates to `MemoryDatabase`."
)


def model_notes(module: ModuleContext) -> list[OldForm]:
    """Return a behaviour note for each renaming attribute and incomplete database class."""
    moves = module.project.moves
    if moves is None:
        return []
    found: list[OldForm] = []
    for model in moves.elements.model_classes:
        if model.module.source is module.source:
            found.extend(_attribute_notes(moves.elements, model))
    for node in ast.walk(module.source.tree):
        if isinstance(node, ast.ClassDef) and _extends_database(module, node):
            ref = ClassRef(module, node)
            if "database_model_class" not in moves.elements.attributes(ref):
                fix = _MISSING_CLASS.format(name=node.name)
                found.append(_note(ref, codes.DATABASE_MODEL_CLASS_MISSING, node, fix))
    return found


def _attribute_notes(elements: ModelElements, model: ClassRef) -> Iterator[OldForm]:
    database_type = elements.database_type(model)
    untyped = database_type == ""
    if not untyped and (
        database_type not in TYPE_WORDS or database_type in COLUMN_TYPES
    ):
        return
    for statement in model.cls.body:
        name, value = _binding(statement)
        form, stored = _rename_form(value, untyped)
        if name is None or stored is None:
            continue
        code = (
            codes.MODEL_RENAME_NEEDS_DATABASE_TYPE
            if untyped
            else codes.MODEL_STRING_ATTRIBUTE_RENAMES
        )
        fix = form.format(name=name, model=model.name, stored=stored)
        yield _note(model, code, statement, fix)


def _rename_form(value: ast.expr | None, untyped: bool) -> tuple[str, str | None]:
    """Return the fix for ``value`` and the stored name it gives, or ``None`` for no rename."""
    text = _string(value)
    if not untyped:
        return _RENAMES, text
    if text is not None:
        return f"{_NEEDS_TYPE} {_NEEDS_FORM}", text
    return _NEEDS_TYPE, _column_name(value)


def _binding(statement: ast.stmt) -> tuple[str | None, ast.expr | None]:
    """Return the one public name that ``statement`` binds and its value."""
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        target: ast.expr = statement.targets[0]
    elif isinstance(statement, ast.AnnAssign):
        target = statement.target
    else:
        return None, None
    if not isinstance(target, ast.Name) or target.id.startswith("_"):
        return None, None
    return target.id, statement.value


def _string(value: ast.expr | None) -> str | None:
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def _column_name(value: ast.expr | None) -> str | None:
    """Return the literal name that a ``Column(...)`` call gives its column."""
    if not isinstance(value, ast.Call) or last_name(value.func) != "Column":
        return None
    named = {keyword.arg: keyword.value for keyword in value.keywords}
    return _string(value.args[0] if value.args else named.get("name"))


def _extends_database(module: ModuleContext, cls: ast.ClassDef) -> bool:
    """Return whether a base of ``cls`` is the removed ``BaseProvider``."""
    for base in cls.bases:
        parts = dotted(base) or [""]
        imported = module.scope.imported.get(parts[0])
        name = imported[2] if len(parts) == 1 and imported else parts[-1]
        if name == "BaseProvider":
            return True
    return False


def _note(ref: ClassRef, code: str, node: ast.stmt, fix: str) -> OldForm:
    source = ref.module.source
    first_line = source.segment(node).splitlines()[0]
    detail = first_line if isinstance(node, ast.ClassDef) else source.segment(node)
    return old_form(
        code, source.path, node.lineno, detail=detail, remediation=fix, behaviour=True
    )
