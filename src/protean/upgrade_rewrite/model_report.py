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
_NO_FIELD = (
    "`{name}` names no field of `{element}`, and a database model refuses such a line. "
    "Remove the line."
)
_OPTION_LINE = " Write `{line}` in the class statement of `{model}` instead."
# The options that a class statement of a database model takes.
_OPTIONS = {"database_type", "part_of", "schema_name"}
# The SQLAlchemy calls that can name the column of a model attribute.
_COLUMN_CALLS = {"Column", "mapped_column"}
_MISSING_CLASS = (
    "Set `database_model_class` on `{name}` to the model class of the adapter, such as "
    "`MemoryModel` for a class that delegates to `MemoryDatabase`."
)


def model_notes(module: ModuleContext) -> list[OldForm]:
    """Return a behaviour note for each model attribute or database class to review.

    The attributes of an abstract model get no note.
    """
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
        element = _element_without(elements, model, name)
        if element is not None:
            fix = _NO_FIELD.format(name=name, element=element.name)
            if name in _OPTIONS and value is not None:
                line = f"{name}={model.module.source.segment(value)}"
                fix += _OPTION_LINE.format(line=line, model=model.name)
        yield _note(model, code, statement, fix)


def _element_without(
    elements: ModelElements, model: ClassRef, name: str
) -> ClassRef | None:
    """Return the element of ``model`` when the source shows that no field of it takes ``name``."""
    classes = elements.classes
    part_of = classes.elements(model.module).option(model.cls, "part_of")
    if part_of is None:
        return None
    element = classes.resolve(model.module, part_of, model.cls)
    if element is None:
        return None
    family = [element, *classes.ancestors(element)]
    identifier = classes.identifier(element)
    names = {
        "id",
        identifier.name if identifier is not None else "id",
        *elements.places.embedded_names(element),
        *(bound for each in family for bound in elements.attributes(each)),
    }
    settled = all(classes.bases(each)[1] for each in family)
    # A model attribute of an embedded value starts with the name of its field.
    embedded = any(name.startswith(f"{bound}_") for bound in names)
    return element if settled and name not in names and not embedded else None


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
    """Return the literal name that a ``Column(...)`` or ``mapped_column(...)`` call gives its column."""
    if not isinstance(value, ast.Call) or last_name(value.func) not in _COLUMN_CALLS:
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
