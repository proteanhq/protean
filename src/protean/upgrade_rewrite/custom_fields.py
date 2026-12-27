"""Read the type and the Pydantic functions that an old ``Custom`` call names."""

from __future__ import annotations

import ast
from dataclasses import dataclass

from protean.upgrade_rewrite.class_form import ModuleContext
from protean.upgrade_rewrite.classes import ClassRef, ProjectClasses
from protean.upgrade_rewrite.field_names import resolve_from
from protean.upgrade_rewrite.field_types import (
    EnumInfo,
    class_binds,
    enum_members,
    is_enum,
)
from protean.upgrade_rewrite.scope import class_bindings, dotted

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
_BARE_COLLECTIONS = {"dict": "dict[str, T]", "list": "list[T]", "set": "set[T]"}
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
_NUMBER_KINDS = {"Decimal", "Float", "Integer"}
# The kinds whose type takes each of these options.
_FITTING_KINDS = {
    "greater_than": _NUMBER_KINDS,
    "less_than": _NUMBER_KINDS,
    "max_length": {"Text"},
    "max_value": _NUMBER_KINDS,
    "min_length": {"Text"},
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
    # False when the source does not show the class.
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
        return self.path in {"int", "str", "uuid.UUID"}

    def takes(self, option: str) -> bool:
        """Return whether the kind of the type allows ``option``.

        An embedded value object refuses more options, which the caller checks.
        """
        if option == "transitions":
            return self.enum is not None
        if option in _BOUNDS and self.needs_functions:
            return True  # A bound limits what the serializer returns.
        return option not in _FITTING_KINDS or self.kind in _FITTING_KINDS[option]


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
        return f"Left unchanged: `field()` has no form for `{name}` in `{argument}`. Move its work into the function that `{option}=` names, then write the new field statement by hand."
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
    text = module.source.segment(expression)
    parts = dotted(expression)
    if not parts:
        return f"Left unchanged: `{text}` is not the name of a class. Write `{name}: {text}` by hand, and pass the options of the call to `field(...)`."
    declared = [s for s, names in class_bindings(cls) if parts[0] in names]
    if any(not isinstance(each, ast.ClassDef) for each in declared):
        return f"Left unchanged: this class also binds `{parts[0]}` to a field or another value, which the annotation `{text}` would read. Rename one of the two, then run the command again."
    path = _outside_path(module, expression, cls)
    if path in _BARE_COLLECTIONS:
        return f"Left unchanged: a bare `{path}` does not state the type of its items. Write `{name}: {_BARE_COLLECTIONS[path]}` by hand, with the item type in place of `T`, and pass the options of the call to `field(...)`."
    if path is not None:
        return CustomType(_KINDS.get(path, "Custom"), path)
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
    if any(is_enum(each.cls) for each in [found, *classes.ancestors(found)]):
        return CustomType(enum=EnumInfo(text, enum_members(found.cls)))
    return CustomType()


def _outside_path(
    module: ModuleContext, expression: ast.expr, cls: ast.ClassDef
) -> str | None:
    """Return the path of the builtin or standard library type that ``expression`` names."""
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
