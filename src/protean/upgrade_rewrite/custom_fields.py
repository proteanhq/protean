"""Read the type and the Pydantic functions that an old ``Custom`` call names."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TypeGuard

from protean.upgrade_rewrite.annotation_shapes import alias_value
from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses, is_none
from protean.upgrade_rewrite.field_names import resolve_from
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    class_binds,
    is_enum,
    mixes_values,
    refused_enum_reason,
)
from protean.upgrade_rewrite.scope import class_bindings, dotted
from protean.upgrade_rewrite.source import SourceFile

# The Pydantic wrapper that each argument takes, and the ``field()`` option it becomes.
_WRAPPERS = {
    "validators": ("PlainValidator", "converter"),
    "serializers": ("PlainSerializer", "serializer"),
}
PLAIN_WRAPPERS = {wrapper for wrapper, _option in _WRAPPERS.values()}
_OTHER_WRAPPERS = {
    "AfterValidator",
    "BeforeValidator",
    "WrapSerializer",
    "WrapValidator",
}
PYDANTIC_MODULES = {
    "pydantic",
    "pydantic.functional_serializers",
    "pydantic.functional_validators",
}
_BUILTIN_TYPES = {"bool", "bytes", "float", "int", "str"}
# The form to write in place of a builtin collection that states no item type.
_BARE_COLLECTIONS = {
    "dict": "dict[str, T]",
    "frozenset": "set[T]",
    "list": "list[T]",
    "set": "set[T]",
    "tuple": "list[T]",
}
_TYPING_MODULES = {"typing", "typing_extensions"}
# The return annotations that a serializer can have for free-form JSON.
_JSON_FORMS = {
    "dict[str, Any]",
    "dict[str, Any] | list[Any]",
    "list[Any]",
    "list[dict[str, Any]]",
}
_STANDARD_TYPES = {
    "datetime": {"date", "datetime", "time", "timedelta"},
    "decimal": {"Decimal"},
    "uuid": {"UUID"},
}
# The field function whose rules apply to each type.
_KINDS = {
    "bool": "Boolean",
    "datetime.date": "Date",
    "datetime.datetime": "DateTime",
    "decimal.Decimal": "Decimal",
    "float": "Float",
    "int": "Integer",
    "str": "Text",
}
# The identity type that each type an identifier can hold stands for.
_IDENTITY_TYPES = {"int": "integer", "str": "string", "uuid.UUID": "uuid"}
_NUMBER_KINDS = {"Decimal", "Float", "Integer"}
_SIZED_KINDS = {"Dict", "List", "Text"}
# The kinds whose type takes each of these options.
_FITTING_KINDS = {
    "greater_than": _NUMBER_KINDS,
    "less_than": _NUMBER_KINDS,
    "max_length": _SIZED_KINDS,
    "max_value": _NUMBER_KINDS,
    "min_length": _SIZED_KINDS,
    "min_value": _NUMBER_KINDS,
    "pattern": {"Text"},
    "precision": {"Decimal"},
    "sanitize": {"Text"},
    "scale": {"Decimal"},
}
_BOUNDS = {"greater_than", "less_than", "max_value", "min_value"}


@dataclass(frozen=True)
class CustomType:
    """The type that a ``Custom`` call names, as far as the source settles it."""

    # The field function whose rules apply, or ``Custom`` when none does.
    kind: str = "Custom"
    # The dotted path of a builtin or standard library type.
    path: str = ""
    enum: EnumInfo | None = None
    value_object: bool = False
    # False when the source does not show the class, or one of its base classes.
    resolved: bool = True

    @property
    def needs_functions(self) -> bool:
        """Return whether the pass treats the type as one that needs a converter and a serializer.

        A class that the source does not resolve is treated as one.
        """
        return not (self.path or self.enum or self.value_object)

    @property
    def identifies(self) -> bool:
        """Return whether an identifier can hold the type."""
        return self.path in _IDENTITY_TYPES

    def takes(self, option: str) -> bool:
        """Return whether the kind of the type allows ``option``.

        An embedded value object refuses more options, which the caller checks.
        """
        if option in _BOUNDS and self.needs_functions:
            return True  # A bound limits what the serializer returns.
        return kind_takes(self.kind, option, enum=self.enum is not None)


def kind_takes(kind: str, option: str, *, enum: bool = False) -> bool:
    """Return whether the annotation of a field of ``kind`` takes ``option``.

    ``enum`` is whether the annotation is an Enum.
    """
    if option == "transitions":
        return enum
    return option not in _FITTING_KINDS or kind in _FITTING_KINDS[option]


@dataclass(frozen=True)
class CustomFunctions:
    """The functions inside the ``PlainValidator`` and the ``PlainSerializer`` of a call."""

    converter: ast.expr | None = None
    serializer: ast.expr | None = None
    # The ``return_type`` of the ``PlainSerializer``.
    return_type: ast.expr | None = None


def read_functions(
    module: ModuleContext, arguments: dict[str, ast.expr]
) -> CustomFunctions | str:
    """Return the functions that ``arguments`` name, or the reason to leave the call."""
    found: dict[str, ast.Call] = {}
    for argument, (_wrapper, option) in _WRAPPERS.items():
        value = arguments.get(argument)
        if value is None:
            continue
        entry = _only_entry(module, argument, value)
        if isinstance(entry, str):
            return entry
        if entry is not None:
            found[option] = entry
    converter, serializer = found.get("converter"), found.get("serializer")
    keywords = serializer.keywords if serializer is not None else []
    return CustomFunctions(
        converter.args[0] if converter is not None else None,
        serializer.args[0] if serializer is not None else None,
        keywords[0].value if keywords else None,
    )


def _only_entry(
    module: ModuleContext, argument: str, value: ast.expr
) -> ast.Call | str | None:
    """Return the one wrapper call in ``value``, None when it is empty, or the reason to leave the call."""
    if not isinstance(value, (ast.List, ast.Tuple)):
        return f"Left unchanged: `{argument}` is not a list or a tuple written in the call. Write its entries in the call, then run the command again."
    found: ast.Call | None = None
    for entry in value.elts:
        reason = _entry_reason(module, entry, argument)
        if reason:
            return reason
        if found is not None:
            wrapper, option = _WRAPPERS[argument]
            return f"Left unchanged: `{argument}` holds a second `{wrapper}`, and `field()` takes one `{option}`. Join the two functions into one, then run the command again."
        assert isinstance(entry, ast.Call)
        found = entry
    return found


def _entry_reason(module: ModuleContext, entry: ast.expr, argument: str) -> str | None:
    """Return why an entry of ``validators`` or ``serializers`` has no new form."""
    wrapper, option = _WRAPPERS[argument]
    if isinstance(entry, ast.Starred):
        return f"Left unchanged: `{argument}` unpacks a value with `*`. Write its entries in the call, then run the command again."
    called = entry.func if isinstance(entry, ast.Call) else entry
    name = resolve_from(
        module, called, PLAIN_WRAPPERS | _OTHER_WRAPPERS, PYDANTIC_MODULES
    )
    if name is not None and name != wrapper:
        return _other_wrapper_reason(name, argument, option)
    if name is None or not isinstance(entry, ast.Call):
        text = module.source.segment(called)
        return f"Left unchanged: the source does not show that `{text}` in `{argument}` is a call of Pydantic's `{wrapper}`. Write `{option}=` with its function by hand."
    allowed = {"return_type"} if wrapper == "PlainSerializer" else set()
    for keyword in entry.keywords:
        if keyword.arg not in allowed:
            passed = f"`{keyword.arg}`" if keyword.arg else "`**`"
            return f"Left unchanged: `{wrapper}` passes {passed}, which `{option}=` has no form for. Write the new field statement by hand."
    if len(entry.args) != 1 or isinstance(entry.args[0], ast.Starred):
        return f"Left unchanged: `{wrapper}` does not pass one function by position. Write the function as its only positional argument, then run the command again."
    return None


def _other_wrapper_reason(name: str, argument: str, option: str) -> str:
    """Return the reason to leave a call whose ``argument`` holds the wrapper ``name``."""
    if name in PLAIN_WRAPPERS:
        other = next(each for each, (own, _) in _WRAPPERS.items() if own == name)
        return f"Left unchanged: this call has a `{name}` in `{argument}`. Move it to `{other}=`, then run the command again."
    return f"Left unchanged: `field()` has no form for `{name}` in `{argument}`. Move its work into the function that `{option}=` names, then write the new field statement by hand."


def read_type(
    module: ModuleContext,
    classes: ProjectClasses,
    expression: ast.expr,
    cls: ast.ClassDef,
    statement: ast.stmt,
    name: str,
) -> CustomType | str:
    """Return the type that ``expression`` names in ``cls``, or the reason to leave the call.

    ``name`` is the field that ``statement`` declares. A class that the source
    does not resolve counts as a type that needs a converter and a serializer.
    """
    parts = dotted(expression)
    if not parts:
        text = module.source.segment(expression)
        if _holds_literal(module, expression):
            return _literal_reason(module, expression, name, text)
        return f"Left unchanged: `{text}` is not the name of a class. Write `{name}: {text}` by hand, and pass the options of the call to `field(...)`."
    text = ".".join(parts)
    declared = [s for s, names in class_bindings(cls) if parts[0] in names]
    if any(not isinstance(each, ast.ClassDef) for each in declared):
        return f"Left unchanged: this class also binds `{parts[0]}` to a field or another value, which the annotation `{text}` would read. Rename one of the two, then run the command again."
    alias = _literal_alias(module, classes, expression, statement)
    if alias is not None:
        return _literal_reason(*alias, name, text)
    path = _outside_path(module, expression, cls)
    if path in _BARE_COLLECTIONS:
        return f"Left unchanged: a bare `{path}` does not state the type of its items. Write `{name}: {_BARE_COLLECTIONS[path]}` by hand, with the item type in place of `T`, and pass the options of the call to `field(...)`."
    if path is not None:
        return CustomType(_KINDS.get(path, "Custom"), path)
    package = _refused_package(module, expression, cls)
    if package == "pydantic":
        return f"Left unchanged: `{text}` comes from `pydantic`, and no field takes a Pydantic type, with or without a converter. Write `{name}` by hand with a type that a field takes, such as `str`, and check the value with `validators=[...]`."
    if package is not None:
        return f"Left unchanged: `{text}` comes from `typing`, and the pass has no form for it. Write `{name}` by hand with a type that a field takes, such as `list[T]`, `dict[str, T]` or a value object."
    nested = declared[0] if len(declared) == 1 and len(parts) == 1 else None
    found = (
        ClassRef(module, nested)
        if isinstance(nested, ast.ClassDef)
        else classes.resolve(module, expression, statement)
    )
    return (
        _project_type(classes, found, text)
        if found is not None
        else CustomType(resolved=False)
    )


def _literal_alias(
    module: ModuleContext,
    classes: ProjectClasses,
    expression: ast.expr,
    at: ast.stmt,
) -> tuple[ModuleContext, ast.expr] | None:
    """Return the type with a ``Literal`` that the alias ``expression`` stands for, with its module."""
    seen: set[ast.AST] = set()
    while True:
        found = classes.fields.bindings(module, expression, at)
        if len(found) != 1:
            return None
        [binding] = found
        node = binding.node
        if binding.module is None or not isinstance(node, ast.stmt) or node in seen:
            return None
        value = alias_value(node)
        if value is None:
            return None
        if _holds_literal(binding.module, value):
            return binding.module, value
        seen.add(node)
        module, expression, at = binding.module, value, node


def _is_literal(node: ast.AST, module: ModuleContext) -> TypeGuard[ast.Subscript]:
    return isinstance(node, ast.Subscript) and bool(
        resolve_from(module, node.value, {"Literal"}, _TYPING_MODULES)
    )


def _holds_literal(module: ModuleContext, expression: ast.expr) -> bool:
    return any(_is_literal(node, module) for node in ast.walk(expression))


def _literal_reason(
    module: ModuleContext, expression: ast.expr, name: str, text: str
) -> str:
    """Return why the pass leaves a type that holds a ``Literal``, with the form to write.

    ``text`` is the type as the call writes it, which can be an alias of ``expression``.
    """
    reason = f"Left unchanged: no field takes the type `{text}`."
    literal = _without_none(module, expression)
    if not _is_literal(literal, module):
        return f"{reason} Write `{name}` by hand with the type of the values in place of the `Literal`, such as `str`, and check the value with `validators=[...]`."
    inner = literal.slice
    parts = inner.elts if isinstance(inner, ast.Tuple) else [inner]
    values = [part for part in parts if not is_none(part)]
    types = {_literal_type(value) for value in values}
    if types not in ({"str"}, {"int"}):
        return f"{reason} Its values are not all `str` or all `int`, so `choices` cannot list them. Write `{name}` by hand with one type that a field takes, such as `str`, and check the value with `validators=[...]`, or declare a class for the value and write a converter and a serializer for it."
    [type_] = types
    choices = ", ".join(module.source.segment(value) for value in values)
    length = (
        " An identifier, a unique field and an index key also need `max_length`."
        if type_ == "str"
        else ""
    )
    return f"{reason} Write `{name}: {type_} | None = field(default=None, choices=[{choices}])` by hand, with the other options of the call. When the call passes `required=True`, `identifier=True` or a default, write `{name}: {type_} = field(choices=[{choices}])` with that option.{length}"


def _literal_type(value: ast.expr) -> str:
    """Return the name of the type of a constant, or an empty string for any other expression."""
    try:
        return type(ast.literal_eval(value)).__name__
    except ValueError:
        return ""


def _without_none(module: ModuleContext, expression: ast.expr) -> ast.expr:
    """Return the ``X`` of ``X | None``, ``None | X`` or ``Optional[X]``, and any other type as it is."""
    if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.BitOr):
        if is_none(expression.right):
            return expression.left
        if is_none(expression.left):
            return expression.right
    if isinstance(expression, ast.Subscript) and resolve_from(
        module, expression.value, {"Optional"}, _TYPING_MODULES
    ):
        return expression.slice
    return expression


def _project_type(
    classes: ProjectClasses, found: ClassRef, text: str
) -> CustomType | str:
    """Return the type that a class of the project gives, or the reason to leave the call."""
    kind = classes.kind(found)
    if kind == "ValueObject":
        return CustomType(value_object=True)
    if kind == "Entity":
        return f"Left unchanged: `{found.name}` is an entity, and the annotation `{text}` makes it a child entity stored in a table of its own. Write that annotation by hand when you want a child entity, or hold the value in a value object."
    if kind == "Aggregate":
        return f"Left unchanged: `{found.name}` is an aggregate, and an annotation cannot name one. Hold its identifier in a plain field, or make `{found.name}` an entity of this aggregate."
    family = [found, *classes.ancestors(found)]
    if any(is_enum(each.module.scope, each.cls) for each in family):
        if mixes_values(found.module.scope, found.cls):
            return refused_enum_reason(text)
        return CustomType(enum=EnumInfo(text, found.cls, found.module.scope))
    if any(_has_typing_base(each, "TypedDict") for each in family):
        return _no_custom_class_reason(text, "a `TypedDict`")
    if _has_typing_base(found, "Protocol") and not _runtime_checkable(found.cls):
        return _no_custom_class_reason(
            text, "a `Protocol` with no `@runtime_checkable`"
        )
    return CustomType(resolved=all(classes.bases(each)[1] for each in family))


def _no_custom_class_reason(text: str, form: str) -> str:
    return f"Left unchanged: `{text}` is {form}, which no field takes, with or without a converter. Declare a value object that holds the parts, and use it as the type."


def _has_typing_base(ref: ClassRef, name: str) -> bool:
    """Return whether a direct base of ``ref`` is ``name`` from ``typing``."""
    bases = (b.value if isinstance(b, ast.Subscript) else b for b in ref.cls.bases)
    return any(
        resolve_from(ref.module, base, {name}, _TYPING_MODULES) for base in bases
    )


def _runtime_checkable(cls: ast.ClassDef) -> bool:
    return any(
        dotted(decorator)[-1:] == ["runtime_checkable"]
        for decorator in cls.decorator_list
    )


def _refused_package(
    module: ModuleContext, expression: ast.expr, cls: ast.ClassDef
) -> str | None:
    """Return the typing module or ``"pydantic"`` when ``expression`` names a member of it, or ``None``.

    A module-level ``NewType`` counts as a member of ``typing``.
    """
    root, *path = dotted(expression)
    scope = module.scope
    if scope.is_local(root, cls):
        origin = (scope.local_import(root, cls) or "").split(".")
    elif root in scope.module_names:
        return "typing" if not path and _is_new_type(module, root) else None
    else:
        found, level = scope.module_of(root)
        origin = found if found is not None and not level else []
    if (
        origin
        and len([*origin, *path]) > 1
        and origin[0] in {*_TYPING_MODULES, "pydantic"}
    ):
        return origin[0]
    return None


def _is_new_type(module: ModuleContext, name: str) -> bool:
    """Return whether a module-level statement assigns a ``NewType(...)`` call to ``name``."""
    return any(
        isinstance(statement, ast.Assign)
        and isinstance(statement.value, ast.Call)
        and any(isinstance(t, ast.Name) and t.id == name for t in statement.targets)
        and resolve_from(module, statement.value.func, {"NewType"}, _TYPING_MODULES)
        is not None
        for statement in module.source.tree.body
    )


def called_function(
    source: SourceFile, expression: ast.expr, readable: frozenset[str]
) -> ast.Lambda | ast.FunctionDef | None:
    """Return the function that ``expression`` is or names, when the module shows it.

    ``readable`` holds the names that one module-level statement binds. A
    decorator can change the arguments and the annotation of a function, so a
    decorated one gives ``None``.
    """
    if isinstance(expression, ast.Lambda):
        return expression
    if not isinstance(expression, ast.Name) or expression.id not in readable:
        return None
    return next(
        (
            statement
            for statement in source.tree.body
            if isinstance(statement, ast.FunctionDef)
            and statement.name == expression.id
            and not statement.decorator_list
        ),
        None,
    )


def takes_one_value(function: ast.Lambda | ast.FunctionDef) -> bool:
    """Return whether a call with one positional value satisfies ``function``."""
    arguments = function.args
    positional = len(arguments.posonlyargs) + len(arguments.args)
    required = positional - len(arguments.defaults)
    return (
        required <= 1
        and (positional > 0 or arguments.vararg is not None)
        and all(default is not None for default in arguments.kw_defaults)
    )


def stores_other_than_text(
    module: ModuleContext, annotation: ast.expr | None, cls: ast.ClassDef
) -> bool:
    """Return whether a return annotation names a scalar type other than ``str``."""
    if annotation is None or not dotted(annotation):
        return False
    path = _outside_path(module, annotation, cls)
    return path is not None and path not in {"str", *_BARE_COLLECTIONS}


def return_annotation_to_add(
    module: ModuleContext, stated: ast.expr | None, cls: ast.ClassDef
) -> str:
    """Return the words that name the annotation a serializer needs, given its ``return_type``."""
    if stated is not None:
        path = _outside_path(module, stated, cls) if dotted(stated) else None
        json_form = {"dict": "dict[str, Any]", "list": "list[Any]"}.get(path or "")
        text = module.source.segment(stated)
        if json_form is not None:
            return f"the return annotation `{json_form}`"
        if path not in {None, *_BARE_COLLECTIONS} or text in _JSON_FORMS:
            return f"the return annotation `{text}`"
    return "a return annotation that names the stored type, such as `str` or `dict[str, Any]`"


def named_identity(
    module: ModuleContext, expression: ast.expr | None, cls: ast.ClassDef
) -> str | None:
    """Return the ``identity_type`` setting whose type ``expression`` names in ``cls``, or ``None``."""
    if expression is None or not dotted(expression):
        return None
    return _IDENTITY_TYPES.get(_outside_path(module, expression, cls) or "")


def _outside_path(
    module: ModuleContext, expression: ast.expr, cls: ast.ClassDef
) -> str | None:
    """Return the path of the type of ``_BUILTIN_TYPES``, ``_BARE_COLLECTIONS`` or ``_STANDARD_TYPES`` that ``expression`` names, or ``None``."""
    parts = dotted(expression)
    scope = module.scope
    if scope.is_local(parts[0], cls):
        origin = scope.local_import(parts[0], cls)
        path = ".".join([origin, *parts[1:]]) if origin else ""
        module_name, _, name = path.rpartition(".")
        return path if name in _STANDARD_TYPES.get(module_name, set()) else None
    for module_name, names in _STANDARD_TYPES.items():
        imported = resolve_from(module, expression, names, {module_name})
        if imported is not None:
            return f"{module_name}.{imported}"
    root = parts[0]
    if (
        len(parts) == 1
        and root in _BUILTIN_TYPES | _BARE_COLLECTIONS.keys()
        and root not in scope.imported
        and root not in scope.modules
        and root not in scope.module_names
        and not class_binds(cls, root)
    ):
        return root
    return None


def outside_field_reason() -> str:
    """Return the reason to leave a ``Custom`` call that no field statement holds."""
    return "Left unchanged: this `Custom` call is outside a class field statement, so the pass has no field name and no annotation to write. Write `<name>: <type> = field(converter=..., serializer=...)` by hand in each class that declares the field."
