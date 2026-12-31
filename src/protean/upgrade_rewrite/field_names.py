"""Find the old field calls of a module and the Protean functions its names reach."""

from __future__ import annotations

import ast
import json
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import zip_longest

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.field_types import class_binds
from protean.upgrade_rewrite.scope import FUNCTIONS, class_bindings, dotted

SCALARS = {
    "String",
    "Text",
    "Integer",
    "Float",
    "Decimal",
    "Boolean",
    "Date",
    "DateTime",
}
IDENTITY_FIELDS = {"Auto", "Identifier"}
# Field functions that hold text. An ``Identifier`` with ``identifier=True`` takes its
# type from the domain's settings instead.
TEXT_FIELDS = {"String", "Text", "Identifier"}
ASSOCIATIONS = {"HasMany", "HasOne"}
# Field functions that name an element class.
ELEMENT_FIELDS = {*ASSOCIATIONS, "Reference", "ValueObject"}
SUPPORTED = {
    *SCALARS,
    *IDENTITY_FIELDS,
    *ELEMENT_FIELDS,
    "Status",
    "List",
    "Dict",
    "Custom",
    "ValueObjectFromEntity",
}
OTHER_FIELDS = {"ValueObjectList"}
FIELD_KINDS = SUPPORTED | OTHER_FIELDS
FIELD_MODULES = {
    "protean.fields",
    "protean.fields.association",
    "protean.fields.basic",
    "protean.fields.containers",
    "protean.fields.embedded",
    "protean.fields.simple",
}
# The ``FIELD_MODULES`` that this release no longer has.
GONE_MODULES = {"protean.fields.containers", "protean.fields.simple"}
# The functions the pass writes, and the modules that export at least one of them in
# this release or an earlier one.
NEW_FUNCTIONS = {"auto", "field", "timestamp"}
NEW_MODULES = {"protean.fields", "protean.fields.simple", "protean.fields.spec"}
POSITIONAL = {
    "Auto": ("increment",),
    "Identifier": ("identifier",),
    "String": ("max_length", "min_length", "sanitize"),
    "Text": ("sanitize",),
    "Integer": ("min_value", "max_value"),
    "Float": ("min_value", "max_value"),
    "Decimal": ("min_value", "max_value", "precision", "scale"),
    "Status": ("enum_cls",),
    "List": ("content_type",),
    "Dict": ("value_type",),
    "HasMany": ("to_cls",),
    "HasOne": ("to_cls",),
    "Reference": ("to_cls",),
    "ValueObject": ("value_object_cls",),
    "ValueObjectFromEntity": ("entity_cls",),
    "Custom": ("python_type",),
}


@dataclass(eq=False)
class FieldCall:
    """One old field call and the statement that holds it."""

    kind: str
    call: ast.Call
    statement: ast.stmt
    # The class whose body scope holds the call. A call inside a method has none.
    owner: ast.ClassDef | None
    # The class and the name the call declares a field on, when it does so directly.
    cls: ast.ClassDef | None
    target: str | None
    # The statement holds more than one field call.
    several: bool = False


def field_calls(module: ModuleContext) -> list[FieldCall]:
    """Return each call of a ``SUPPORTED`` field in ``module`` that is no argument of a field call.

    A ``ValueObjectFromEntity`` or a ``ValueObject`` inside a field that is not
    ``SUPPORTED`` counts too.
    """
    found: list[FieldCall] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Call):
            kind = resolve_field(module, node.func)
            if kind is not None:
                if kind in SUPPORTED:
                    found.append(_field_call(module, node, kind))
                else:
                    found.extend(
                        _field_call(module, inner, held)
                        for held in ("ValueObjectFromEntity", "ValueObject")
                        for inner in _calls_of(module, node, held)
                    )
                return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(module.source.tree)
    counts: dict[ast.stmt, int] = {}
    for site in found:
        counts[site.statement] = counts.get(site.statement, 0) + 1
    for site in found:
        site.several = counts[site.statement] > 1
    return found


def entity_projections(module: ModuleContext, node: ast.AST) -> list[ast.Call]:
    """Return each ``ValueObjectFromEntity`` call in ``node``."""
    return _calls_of(module, node, "ValueObjectFromEntity")


def _calls_of(module: ModuleContext, node: ast.AST, kind: str) -> list[ast.Call]:
    return [
        inner
        for inner in ast.walk(node)
        if isinstance(inner, ast.Call) and resolve_field(module, inner.func) == kind
    ]


def value_object_reads(module: ModuleContext) -> list[ast.expr]:
    """Return each read of the ``ValueObject`` field in ``module`` that ``field_calls`` does not cover.

    A read in an argument that the rewrite of a field call copies counts too. A name
    that a star import can bind to the value object base class is left out.
    """
    found: list[ast.expr] = []

    def visit(node: ast.AST, copied: bool = False) -> None:
        if isinstance(node, (ast.Name, ast.Attribute)) and _reads_field(module, node):
            found.append(node)
            return
        children: Iterable[ast.AST] = ast.iter_child_nodes(node)
        if isinstance(node, ast.Call) and not copied:
            kind = resolve_field(module, node.func)
            if kind in SUPPORTED:
                children, copied = _copied_arguments(kind, node), True
        for child in children:
            visit(child, copied)

    visit(module.source.tree)
    return found


def _reads_field(module: ModuleContext, node: ast.Name | ast.Attribute) -> bool:
    """Return whether ``node`` loads the ``ValueObject`` field and cannot be the base class."""
    return (
        isinstance(node.ctx, ast.Load)
        and resolve_field(module, node) == "ValueObject"
        and not _may_be_the_base(module, node)
    )


def _copied_arguments(kind: str, call: ast.Call) -> list[ast.expr]:
    """Return the arguments of an old field call, apart from the one that names its element or item type."""
    converted = {"content_type", "value_type"}
    if kind in ELEMENT_FIELDS or kind == "ValueObjectFromEntity":
        converted.update(POSITIONAL[kind])
    names = POSITIONAL.get(kind, ())
    named = [*zip_longest(names[: len(call.args)], call.args)]
    named += [(keyword.arg, keyword.value) for keyword in call.keywords]
    return [value for name, value in named if name not in converted]


def _may_be_the_base(module: ModuleContext, node: ast.Name | ast.Attribute) -> bool:
    """Return whether a star import can bind ``node`` to the value object base class."""
    if not isinstance(node, ast.Name) or node.id in module.scope.imported:
        return False
    return any(
        level or imported_module not in FIELD_MODULES
        for imported_module, level, _conditional in module.scope.star_imports
    )


def extends(module: ModuleContext, node: ast.expr) -> bool:
    """Return whether ``node`` is a base in a class statement."""
    parent = module.source.parents.get(node)
    return isinstance(parent, ast.ClassDef) and node in parent.bases


def _field_call(module: ModuleContext, call: ast.Call, kind: str) -> FieldCall:
    parents = module.source.parents
    statement = parents.get(call)
    while statement is not None and not isinstance(statement, ast.stmt):
        statement = parents.get(statement)
    assert isinstance(statement, ast.stmt)
    parent = parents.get(statement)
    cls = parent if isinstance(parent, ast.ClassDef) else None
    target = declared_name(statement) if cls is not None else None
    if target is not None and field_value(statement) is not call:
        target = None
    return FieldCall(kind, call, statement, _class_around(module, call), cls, target)


def declared_name(statement: ast.stmt) -> str | None:
    """Return the one name that an assignment or an annotation binds."""
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
        target = statement.targets[0]
    elif isinstance(statement, ast.AnnAssign):
        target = statement.target
    else:
        return None
    return target.id if isinstance(target, ast.Name) else None


def field_value(statement: ast.stmt) -> ast.expr | None:
    """Return the value that a field statement assigns, or the annotation when it assigns none."""
    if isinstance(statement, ast.Assign):
        return statement.value
    if isinstance(statement, ast.AnnAssign):
        return statement.value if statement.value is not None else statement.annotation
    return None


def quoted_expression(text: str) -> ast.expr | None:
    """Return the expression that a quoted annotation holds, or ``None`` for text that is none."""
    try:
        return ast.parse(text, mode="eval").body
    # A lone surrogate raises ``UnicodeEncodeError``, which is a ``ValueError``.
    except (SyntaxError, ValueError):
        return None


def is_class_variable(annotation: ast.expr) -> bool:
    """Return whether ``annotation``, quoted or not, is ``ClassVar``, with or without a type, alone or in ``Annotated``."""
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        parsed = quoted_expression(annotation.value)
        return parsed is not None and is_class_variable(parsed)
    head = annotation.value if isinstance(annotation, ast.Subscript) else annotation
    if (
        isinstance(annotation, ast.Subscript)
        and dotted(head)[-1:] == ["Annotated"]
        and isinstance(annotation.slice, ast.Tuple)
        and annotation.slice.elts
    ):
        return is_class_variable(annotation.slice.elts[0])
    return dotted(head)[-1:] == ["ClassVar"]


def assigned_names(cls: ast.ClassDef) -> set[str]:
    """Return the names that assignments in the class body bind, except a ``ClassVar``."""
    return {
        name
        for statement, names in class_bindings(cls)
        if isinstance(statement, ast.Assign)
        or (
            isinstance(statement, ast.AnnAssign)
            and not is_class_variable(statement.annotation)
        )
        for name in names
    }


def quoted_text(text: str) -> str:
    """Return the string literal that holds ``text``."""
    return json.dumps(text, ensure_ascii=False)


def quoted_annotations(tree: ast.AST) -> list[tuple[ast.Constant, ast.expr]]:
    """Return each quoted text in an annotation under ``tree``, with the expression it holds."""
    annotations = [
        annotation
        for node in ast.walk(tree)
        for annotation in (
            getattr(node, "annotation", None),
            getattr(node, "returns", None),
        )
        if isinstance(annotation, ast.expr)
    ]
    texts = [
        node
        for annotation in annotations
        for node in ast.walk(annotation)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]
    parsed = [(text, quoted_expression(str(text.value))) for text in texts]
    return [(text, held) for text, held in parsed if held is not None]


def quoted_calls(module: ModuleContext) -> list[FieldCall]:
    """Return each call of a ``SUPPORTED`` field that is the whole quoted annotation of a statement.

    A statement that also assigns such a call is left out. The source has no segment
    for the nodes of a returned call.
    """
    parents = module.source.parents
    found = []
    for text, held in quoted_annotations(module.source.tree):
        statement = parents.get(text)
        if not isinstance(held, ast.Call) or not isinstance(statement, ast.AnnAssign):
            continue
        kind = resolve_field(module, held.func)
        if kind in SUPPORTED and not _is_supported_call(module, statement.value):
            parent = parents.get(statement)
            cls = parent if isinstance(parent, ast.ClassDef) else None
            target = declared_name(statement) if cls is not None else None
            owner = _class_around(module, statement)
            found.append(FieldCall(kind, held, statement, owner, cls, target))
    return found


def _is_supported_call(module: ModuleContext, value: ast.expr | None) -> bool:
    return (
        isinstance(value, ast.Call) and resolve_field(module, value.func) in SUPPORTED
    )


def bound_arguments(kind: str, call: ast.Call) -> dict[str, ast.expr] | None:
    """Return the arguments of an old field call by name.

    ``None`` means the call unpacks arguments or passes too many of them by
    position.
    """
    names = POSITIONAL.get(kind, ())
    if (
        len(call.args) > len(names)
        or any(isinstance(value, ast.Starred) for value in call.args)
        or any(keyword.arg is None for keyword in call.keywords)
    ):
        return None
    found = dict(zip(names, call.args, strict=False))
    found.update({k.arg: k.value for k in call.keywords if k.arg is not None})
    return found


def element_expression(kind: str, call: ast.Call) -> ast.expr | None:
    """Return the class or the quoted name that an element field call names."""
    if call.args:
        first = call.args[0]
        return None if isinstance(first, ast.Starred) else first
    name = POSITIONAL[kind][0]
    return next((k.value for k in call.keywords if k.arg == name), None)


def error_messages_text(
    module: ModuleContext, expression: ast.expr
) -> tuple[str | None, list[str], str | None]:
    """Return the new text of ``error_messages``, its keys, and the reason it has none."""
    if not isinstance(expression, ast.Dict):
        return (
            None,
            [],
            "Left unchanged: `error_messages` must be a dictionary the pass can read.",
        )
    parts = []
    keys = []
    for key_node, value_node in zip(expression.keys, expression.values, strict=True):
        if not isinstance(key_node, ast.Constant) or not isinstance(
            key_node.value, str
        ):
            return (
                None,
                [],
                "Left unchanged: every `error_messages` key must be a string literal.",
            )
        old = key_node.value
        new = {"invalid": "type", "invalid_choice": "choices"}.get(old, old)
        keys.append(new)
        key = json.dumps(new)
        parts.append(f"{key}: {module.source.segment(value_node)}")
    return "{" + ", ".join(parts) + "}", keys, None


def conditional_import(module: ModuleContext, expression: ast.expr) -> bool:
    """Return whether an import inside a module-level block binds the field function."""
    parts = dotted(expression)
    if not parts:
        return False
    if parts[0] in module.scope.conditional_imports:
        return True
    return isinstance(expression, ast.Name) and any(
        name in FIELD_MODULES and not level and conditional
        for name, level, conditional in module.scope.star_imports
    )


def resolve_field(module: ModuleContext, expression: ast.expr) -> str | None:
    """Return the Protean field kind ``expression`` calls, if its import proves it."""
    return resolve_from(module, expression, FIELD_KINDS, FIELD_MODULES)


def resolve_new(module: ModuleContext, expression: ast.expr) -> str | None:
    """Return the function of the new field form that ``expression`` calls, if its import proves it."""
    return resolve_from(module, expression, NEW_FUNCTIONS, NEW_MODULES)


def resolve_from(
    module: ModuleContext, expression: ast.expr, names: set[str], modules: set[str]
) -> str | None:
    """Return the one of ``names`` that ``expression`` reaches through an import of ``modules``."""
    if isinstance(expression, ast.Name):
        return _direct(module, expression, names, modules)
    return _through_module(module, expression, names, modules)


def _direct(
    module: ModuleContext, expression: ast.Name, names: set[str], modules: set[str]
) -> str | None:
    """Resolve a function imported under a local name."""
    if _rebound(module, expression.id, expression):
        return None
    imported = module.scope.imported.get(expression.id)
    if imported is not None:
        if imported[1] or imported[0] not in modules:
            return None
        return imported[2] if imported[2] in names else None
    if expression.id in names and any(
        imported_module in modules and not level
        for imported_module, level, _conditional in module.scope.star_imports
    ):
        return expression.id
    return None


def _through_module(
    module: ModuleContext, expression: ast.expr, names: set[str], modules: set[str]
) -> str | None:
    """Resolve a function reached through an imported module."""
    parts = dotted(expression)
    if len(parts) < 2 or parts[-1] not in names:
        return None
    root, *path = parts
    if _rebound(module, root, expression):
        return None
    name = path.pop()
    base = _imported_module(module, root)
    if base is None:
        return None
    return name if ".".join([base, *path]) in modules else None


def _rebound(module: ModuleContext, name: str, node: ast.AST) -> bool:
    """Return whether a binding other than a module-level import owns ``name`` at ``node``."""
    return (
        name in module.scope.module_names
        or module.scope.is_local(name, node)
        or _class_shadows(module, name, node)
    )


def _class_around(module: ModuleContext, node: ast.AST) -> ast.ClassDef | None:
    """Return the class whose body scope holds ``node``."""
    current = module.source.parents.get(node)
    while current is not None and not isinstance(current, (*FUNCTIONS, ast.ClassDef)):
        current = module.source.parents.get(current)
    return current if isinstance(current, ast.ClassDef) else None


def _class_shadows(module: ModuleContext, name: str, node: ast.AST) -> bool:
    """Return whether the class body whose scope holds ``node`` binds ``name``."""
    cls = _class_around(module, node)
    return cls is not None and class_binds(cls, name)


def _imported_module(module: ModuleContext, root: str) -> str | None:
    """Return the absolute module that ``root`` binds."""
    imported = module.scope.imported.get(root)
    if imported is not None and not imported[1]:
        return ".".join(part for part in (imported[0], imported[2]) if part)
    return module.scope.modules.get(root)
