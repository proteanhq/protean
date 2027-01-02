"""Check the ``@computed`` methods of an element class and build their fields.

Each element kind calls
:func:`check_computed_methods` before Pydantic builds its model, and adds the
fields :func:`computed_fields` returns to its field registry. The fields stay out
of ``model_fields``, so Pydantic neither takes nor stores a value for one.
"""

import inspect
import sys
import types
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, NamedTuple, override

from annotated_types import MinLen
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from protean.exceptions import (
    IncorrectUsageError,
    ValidationError,
)
from protean.fields.base import _FieldBase
from protean.fields.computed import assignment_error, computed
from protean.fields.legal_types import (
    _is_value_object,
    check_annotation,
    named_elements,
)
from protean.fields.resolved import COMPUTED_VALUE_MESSAGE, ResolvedField
from protean.fields.shared_names import (
    NameScope,
    QuotedName,
    settle_names,
)
from protean.fields.spec import (
    _UNRESOLVED,
    _UNSET,
    FieldSpec,
    _AnnotationReader,
    _expand_field_type,
    _FieldDeclaration,
    _has_factory_type,
    _names_quoted_in,
    _resolve_nested,
    _spec_from_annotation,
    _spec_from_shared_use,
    _split_optional,
    class_scope,
    enclosing_names,
    evaluate_annotation,
    holds_forward_reference,
)
from protean.utils import DomainObjects, computed_id_message
from protean.utils.reflection import (
    _FIELDS,
    _is_computed,
)

# CI measures coverage on the ``.python-version`` Python alone, so a branch for
# an earlier version carries a ``pragma``.
if sys.version_info >= (3, 14):  # pragma: no branch
    import annotationlib


def refuse_computed_assignment(instance: object, name: str) -> None:
    """Raise when ``name`` is a ``@computed`` field of ``instance``.

    Raises:
        InvalidOperationError: The message names the class and the field.
    """
    if _is_computed(type(instance), name):
        raise assignment_error(type(instance), name)


def refuse_computed_values(cls: type, values: Mapping[str, Any]) -> None:
    """Raise when ``values`` names a ``@computed`` field of ``cls``.

    Raises:
        ValidationError: The error holds one message under each such field.
    """
    errors = {
        name: [COMPUTED_VALUE_MESSAGE] for name in values if _is_computed(cls, name)
    }
    if errors:
        raise ValidationError(errors)


@dataclass(frozen=True)
class _ComputedMethod:
    """A ``@computed`` method and the class whose body holds it."""

    name: str
    owner: type
    declared: computed[Any]


def _computed_methods(cls: type) -> dict[str, _ComputedMethod]:
    """Return each ``@computed`` method of ``cls``, in the order declared, base classes first.

    As in Python, the first class in the MRO that holds a name decides what the
    name is.
    """
    holders: dict[str, tuple[type, Any]] = {}
    for held in reversed(cls.__mro__):
        for name, value in vars(held).items():
            holders[name] = (held, value)
    return {
        name: _ComputedMethod(name, owner, value)
        for name, (owner, value) in holders.items()
        if isinstance(value, computed)
    }


def check_computed_methods(cls: type) -> None:
    """Raise when a ``@computed`` method of ``cls`` cannot declare a field.

    Raises:
        IncorrectUsageError: ``@computed`` wraps something other than a
            function, or ``@property``, ``@cached_property``, ``@classmethod``
            or ``@staticmethod`` wraps ``@computed``. Also raised when the
            method takes no ``self`` or takes another parameter, is a coroutine
            or generator function, has no return annotation, has a name that
            starts with an underscore, or has the name of a declared field. An
            aggregate, an entity and a projection refuse a method named ``id``.
    """
    for held in cls.__mro__:
        for name, value in vars(held).items():
            if isinstance(_wrapped_by(value), computed):
                raise _stacked_error(held, name, f"@{type(value).__name__}")
    _refuse_computed_id(cls)
    for name, found in _computed_methods(cls).items():
        _check_method(found)
        if _declares_field(cls, name):
            raise IncorrectUsageError(
                f"`{cls.__name__}` declares `{name}` both as a field and as a "
                f"`@computed` method. Remove one of them, or rename it."
            )


_IDENTIFIED_KINDS = (
    DomainObjects.AGGREGATE,
    DomainObjects.ENTITY,
    DomainObjects.PROJECTION,
)


def _refuse_computed_id(cls: type) -> None:
    # Protean adds an ``id`` field to these kinds after this check, and the
    # added field would replace the method.
    if getattr(cls, "element_type", None) in _IDENTIFIED_KINDS and any(
        isinstance(vars(held).get("id"), computed) for held in cls.__mro__
    ):
        raise IncorrectUsageError(computed_id_message(cls.__name__))


def refuse_computed_methods(event_cls: type) -> None:
    """Raise when the event class ``event_cls`` has a ``@computed`` method.

    Raises:
        IncorrectUsageError: The message names the event, the method and
            ``@property``.
    """
    wrapped = (
        name
        for held in event_cls.__mro__
        for name, value in vars(held).items()
        if isinstance(_wrapped_by(value), computed)
    )
    for name in (*_computed_methods(event_cls), *wrapped):
        raise IncorrectUsageError(
            f"The event `{event_cls.__name__}` declares `{name}` with `@computed`. "
            f"An event records what happened, so it stores only the values it was "
            f"raised with. Declare `{name}` with `@property`, or as a field that "
            f"the code raising the event fills."
        )


def find_computed_value_object(annotation: Any) -> tuple[type, str] | None:
    """Return the first value object in ``annotation`` with a ``@computed`` method, and its name.

    The search covers list, set and dict items, and the fields of each value
    object at every depth. A class still named by a string is skipped.
    """
    return _find_computed(annotation, set())


def _find_computed(annotation: Any, seen: set[type]) -> tuple[type, str] | None:
    if not _is_value_object(annotation):
        found = (_find_computed(arg, seen) for arg in typing.get_args(annotation))
        return next(filter(None, found), None)
    if annotation in seen:
        return None
    seen.add(annotation)
    fields = getattr(annotation, _FIELDS, {})
    for name, field in fields.items():
        if field.computed:
            return annotation, name
    nested = (_find_computed(_held_type(field), seen) for field in fields.values())
    return next(filter(None, nested), None)


def _held_type(field: Any) -> Any:
    """Return the type of the value ``field`` holds."""
    return field._python_type if isinstance(field, ResolvedField) else None


def refuse_computed_value_objects(event_cls: type) -> None:
    """Raise when a field of the event class ``event_cls`` holds a value object with ``@computed``.

    Raises:
        IncorrectUsageError: The message names the event, the field, the value
            object, its method and ``@property``.
    """
    for name, field in getattr(event_cls, _FIELDS, {}).items():
        found = find_computed_value_object(_held_type(field))
        if found is None:
            continue
        holder, method = found
        raise IncorrectUsageError(
            f"The field `{name}` of the event `{event_cls.__name__}` holds the "
            f"value object `{holder.__name__}`, which declares `{method}` with "
            f"`@computed`. An event stores only the values it was raised with, and a "
            f"changed formula would change what it reports. Declare `{method}` with "
            f"`@property` on `{holder.__name__}`, or give the event a value object "
            f"with no `@computed` method."
        )


def _wrapped_by(value: Any) -> Any:
    """Return what a built-in method decorator wraps, or ``None`` when ``value`` is not one."""
    if isinstance(value, property):
        return value.fget
    if isinstance(value, cached_property):
        return value.func
    if isinstance(value, (classmethod, staticmethod)):
        return value.__func__
    return None


def _check_method(found: _ComputedMethod) -> None:
    name, owner, method = found.name, found.owner, found.declared.method
    if isinstance(method, (property, cached_property)):
        raise _stacked_error(owner, name, f"@{type(method).__name__}")
    if not isinstance(method, types.FunctionType):
        raise _stacked_error(owner, name, f"a `{type(method).__name__}`")
    if name.startswith("_"):
        bare = name.lstrip("_")
        rename = f"Rename it to `{bare}`" if bare.isidentifier() else "Rename it"
        raise IncorrectUsageError(
            f"`{owner.__name__}.{name}` is a `@computed` method whose name starts "
            f"with an underscore. {rename}, because a field name starts with a "
            f"letter."
        )
    if _returns_unfinished(method):
        raise IncorrectUsageError(
            f"`{owner.__name__}.{name}` is a `@computed` method declared with "
            f"`async def` or `yield`, so a call returns no value. Write a plain "
            f"`def {name}(self)` that returns the value."
        )
    parameters = _parameters_met(method)
    if not parameters.positional:
        raise IncorrectUsageError(
            f"`{owner.__name__}.{name}` is a `@computed` method that takes no "
            f"`self`. Write it as `def {name}(self)`."
        )
    extra = (*parameters.positional[1:], *parameters.others)
    if extra:
        listed = ", ".join(f"`{parameter}`" for parameter in extra)
        raise IncorrectUsageError(
            f"`{owner.__name__}.{name}` is a `@computed` method that takes "
            f"{listed}. It takes `self` alone. Remove the other parameters, or "
            f"remove `@computed` and call it as a method."
        )
    if "return" not in _annotations_of(method):
        raise IncorrectUsageError(
            f"`{owner.__name__}.{name}` is a `@computed` method with no return "
            f"annotation. Annotate the type it returns, as in "
            f"`def {name}(self) -> int:`."
        )


def _returns_unfinished(method: Callable[..., Any]) -> bool:
    """Return whether a call of ``method`` gives a coroutine or a generator."""
    return (
        inspect.iscoroutinefunction(method)
        or inspect.isgeneratorfunction(method)
        or inspect.isasyncgenfunction(method)
    )


class _Parameters(NamedTuple):
    """The parameter names of a function."""

    positional: tuple[str, ...]
    others: tuple[str, ...]


def _parameters_met(method: types.FunctionType) -> _Parameters:
    """Return the parameters that a call of ``method`` has to fit.

    A wrapper that ``functools.wraps`` made and that passes ``*args`` on takes
    the parameters of the function it wraps.
    """
    # ``inspect.signature`` evaluates the annotations, which can fail before the
    # classes they name exist.
    code = method.__code__
    count = code.co_argcount + code.co_kwonlyargcount
    has_args = bool(code.co_flags & inspect.CO_VARARGS)
    wrapped = getattr(method, "__wrapped__", None)
    if (
        has_args
        and code.co_argcount <= 1
        and not code.co_kwonlyargcount
        and isinstance(wrapped, types.FunctionType)
    ):
        return _parameters_met(wrapped)
    total = count + has_args + bool(code.co_flags & inspect.CO_VARKEYWORDS)
    names = code.co_varnames
    return _Parameters(names[: code.co_argcount], names[code.co_argcount : total])


def _stacked_error(owner: type, name: str, on: str) -> IncorrectUsageError:
    shown = on if on.startswith("a ") else f"`{on}`"
    return IncorrectUsageError(
        f"`{owner.__name__}.{name}` stacks `@computed` with {shown}. Write "
        f"`@computed` alone on the method."
    )


def _declares_field(cls: type, name: str) -> bool:
    """Return whether ``cls`` or a base of it declares ``name`` as a field that holds a value."""
    if name in getattr(cls, "model_fields", {}):
        return True
    for held in cls.__mro__:
        if held is BaseModel:
            continue
        field = vars(held).get(_FIELDS, {}).get(name)
        if field is not None and not field.computed:
            return True
        if name in inspect.get_annotations(held):
            return True
        if isinstance(vars(held).get(name), (FieldSpec, _FieldBase, _FieldDeclaration)):
            return True
    return False


def _annotations_of(method: Callable[..., Any]) -> dict[str, Any]:
    """Return the annotations of ``method``, as text when Python cannot evaluate them yet."""
    try:
        annotations = inspect.get_annotations(method)
    except Exception:
        # Python 3.14 and later evaluate an annotation when code reads it. A
        # name can be undefined, or name another method of the class body.
        if sys.version_info < (3, 14):  # pragma: no cover
            raise
        return _annotation_texts(method)
    if sys.version_info >= (3, 14) and _holds_method(annotations.get("return")):
        return _annotation_texts(method)
    return annotations


def _holds_method(annotation: Any) -> bool:
    """Return whether a class body name such as ``date`` hid the type ``annotation`` names."""
    if isinstance(annotation, (computed, types.FunctionType, property)):
        return True
    return any(_holds_method(arg) for arg in typing.get_args(annotation))


def _annotation_texts(method: Callable[..., Any]) -> dict[str, Any]:
    if sys.version_info < (3, 14):  # pragma: no cover
        return inspect.get_annotations(method)
    return annotationlib.get_annotations(method, format=annotationlib.Format.STRING)


def computed_fields(cls: type) -> dict[str, ResolvedField]:
    """Return a new field for each ``@computed`` method of ``cls``, keyed by name.

    A field whose return annotation names a class that is not defined yet keeps
    the annotation as written, and :func:`resolve_computed_field` completes it.

    Raises:
        IncorrectUsageError: The return annotation is not a legal field type or
            names an entity. Or the module of a ``type`` statement in it binds a
            name that the statement quotes to one class, and the body or module of
            the class that holds the method binds the name to another.
    """
    methods = _computed_methods(cls)
    fields: dict[str, ResolvedField] = {}
    for name, found in methods.items():
        hidden = {**inspect.get_annotations(found.owner), **methods}
        reader = _AnnotationReader(found.owner, hidden)
        raw = _annotations_of(found.declared.method)["return"]
        evaluated = _resolve_nested(reader.evaluate(raw), reader)
        annotation = raw if evaluated is _UNRESOLVED else evaluated
        field = ComputedField(name, FieldInfo(annotation=annotation), annotation)
        field.owner = found.owner
        if not holds_forward_reference(annotation):
            _bind_annotation(cls, field, annotation)
        fields[name] = field
    return fields


class ComputedField(ResolvedField):
    """The registry entry of a ``@computed`` field.

    ``owner`` is the class whose body holds the method. ``quoted`` holds the names
    quoted in the shared types of the return annotation.
    """

    computed = True
    owner: type
    quoted: tuple[QuotedName, ...] = ()
    # The spec of the return annotation.
    spec: FieldSpec | None = None

    @override
    def _bind(self, field_info: Any, python_type: Any) -> None:
        super()._bind(field_info, python_type)
        self.required = False

    @property
    def unresolved(self) -> bool:
        """Whether the return annotation still names a class that is not defined."""
        return holds_forward_reference(self._python_type)


def settle_computed_names(
    cls: type, field: ComputedField, registered: Mapping[str, type]
) -> dict[str, type]:
    """Return the class that each name quoted in the shared types of ``field`` has in the module of its statement.

    A name that no place of the using side binds is left out. ``registered`` holds
    the registered elements by name.

    Raises:
        IncorrectUsageError: The body or module of the class that holds the
            method, the function that defines that class, or ``registered`` gives
            a name another class. When a plain mixin holds the method, the
            function that defines ``cls`` counts instead.
    """
    # A plain mixin has no stored function names, so those of ``cls`` count.
    definer = field.owner if issubclass(field.owner, BaseModel) else cls
    enclosing = NameScope(definer.__module__, (), enclosing_names(definer))
    return settle_names(
        cls.__name__,
        field.field_name,
        field.quoted,
        [_owner_scope(field), enclosing],
        registered,
    )


def _owner_scope(field: ComputedField) -> NameScope:
    return class_scope(field.owner, hidden=_computed_methods(field.owner))


def resolve_computed_field(
    cls: type, field: ComputedField, namespace: Mapping[str, Any]
) -> None:
    """Complete ``field`` with the class names in its return annotation read from ``namespace``.

    Raises:
        IncorrectUsageError: The annotation does not evaluate to a type, is not a
            legal field type or names an entity. Or a name quoted in a shared type
            means two classes, as ``computed_fields`` raises.
    """
    annotation = evaluate_annotation(
        cls.__name__, field.field_name, field._python_type, namespace
    )
    _bind_annotation(cls, field, annotation)


def _bind_annotation(cls: type, field: ComputedField, annotation: Any) -> None:
    owner, name = field.owner.__name__, field.field_name
    if annotation is None or annotation is type(None):
        raise IncorrectUsageError(
            f"`{owner}.{name}` is a `@computed` method that returns `None`. "
            f"Annotate the type of the value it computes, as in "
            f"`def {name}(self) -> int:`."
        )
    expanded, use = _expand_field_type(owner, name, annotation)
    if use is not None:
        field.quoted = _names_quoted_in(use)
        settle_names(cls.__name__, name, field.quoted, [_owner_scope(field)])
    _refuse_entities(owner, name, expanded)
    options = use.option_names() if use is not None else set()
    item_options = use.item_option_names() if use is not None else set()
    check_annotation(owner, name, expanded, options, item_options, returned=True)
    if use is not None and use.declares_options():
        spec: FieldSpec | None = _spec_from_shared_use(
            owner, name, use, _UNSET, expanded
        )
    elif _has_factory_type(_split_optional(expanded)[0]):
        spec = _spec_from_annotation(expanded, _UNSET, None)
    else:
        spec = None
    field.spec = spec
    info = (
        FieldInfo.from_annotation(expanded)
        if spec is None
        else _field_info_without_floors(spec)
    )
    field._bind(info, info.annotation)


def _field_info_without_floors(spec: FieldSpec) -> FieldInfo:
    """Return the ``FieldInfo`` of ``spec`` without the minimum length an annotation implies.

    A method can compute ``""`` or an empty list.
    """
    for part in (spec, spec._item_spec):
        if part is None:
            continue
        # ``required`` decides whether the built type takes ``None`` once
        # ``_accepts_none`` is unset.
        part.required = not part._accepts_none
        part._accepts_none = None
        if part.min_length is None:
            part.min_length = 0
    info = FieldInfo.from_annotation(spec.resolve_annotated())
    info.metadata = [item for item in info.metadata if item != MinLen(0)]
    return info


def _refuse_entities(owner: str, name: str, annotation: Any) -> None:
    found = named_elements(annotation)
    if found:
        raise IncorrectUsageError(
            f"`{owner}.{name}` is a `@computed` method that returns the entity "
            f"`{found[0].__name__}`. A computed field holds no entity or "
            f"aggregate. Declare a value object with the fields it needs, and "
            f"return it."
        )
