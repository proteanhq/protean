"""Judge the type annotation of a domain field against the legal list.

``resolve_fieldspecs`` calls :func:`check_element_reference` and then
:func:`check_annotation` on each annotation an element class declares itself
or takes from a mixin. The legal types are a scalar type, an Enum, a value
object, a ``list``, ``set`` or ``str``-keyed ``dict`` of these, and the
free-form JSON forms, each also with ``| None``. With a converter and a
serializer, a class that :func:`is_custom_class` accepts is legal too. So is a
child entity, with or without ``| None``, and a ``list`` of child entities.
Every other annotation raises with a message that names the form to write.
"""

import dataclasses
import datetime as _dt
import decimal
import functools
import inspect
import re
import types
import typing
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from enum import Enum
from typing import (
    Annotated,
    Any,
    ClassVar,
    Final,
    ForwardRef,
    Literal,
    Union,
    get_args,
    get_origin,
)

from protean.exceptions import IncorrectUsageError
from protean.fields.association import Association, Reference
from protean.fields.conversion import callable_name, return_annotation
from protean.fields.embedded import _DescriptorRefusesDict, _RefusesDict
from protean.fields.resolved import enum_value_type
from protean.utils import DomainObjects

_SCALARS: tuple[type, ...] = (
    str,
    int,
    float,
    bool,
    decimal.Decimal,
    _dt.date,
    _dt.datetime,
    _dt.time,
    _dt.timedelta,
    bytes,
    uuid.UUID,
)

_ENTITY_KINDS = (DomainObjects.ENTITY, DomainObjects.AGGREGATE)

_NONE = type(None)

_FIELD_CALL = (
    "Write the plain type and state its rules in `field(...)`, or keep an "
    "old-form field function such as `String(max_length=...)`."
)
_VALUE_OBJECT = "Declare a value object that holds the parts, and use it as the type."
_VALUE_OBJECT_OR_CONVERSION = (
    "Declare a value object that holds the parts, and use it as the type, or "
    "keep the class and declare the field with "
    "`field(converter=..., serializer=...)`."
)
_ENUM_VALUES = "Write an Enum whose values are all `str` or all `int`."


def check_annotation(
    owner: str,
    name: str,
    annotation: Any,
    options: Collection[str] = (),
    item_options: Collection[str] = (),
) -> None:
    """Raise when ``annotation`` is not a legal domain field type.

    ``owner`` is the name of the class that declares the field ``name``.
    ``options`` names the ``field()`` options of the field, and
    ``item_options`` those of the shared type of each item. ``converter`` and
    ``serializer`` together make a class that :func:`is_custom_class` accepts
    legal at their position.

    Raises:
        IncorrectUsageError: The annotation is outside the legal list. The
            message names the class, the field and the form to write.
    """
    advice = _top_level_advice(annotation)
    if advice == _VALUE_OBJECT:
        advice = _custom_class_advice(annotation, options, item_options)
    if advice is not None:
        raise IncorrectUsageError(
            f"Field `{name}` of `{owner}` is annotated `{_shown(annotation)}`, "
            f"which is not a legal field type. {advice}"
        )


_CONVERSION_OPTIONS = ("converter", "serializer")


def _custom_class_advice(
    annotation: Any, options: Collection[str], item_options: Collection[str]
) -> str | None:
    """Return the advice for a class outside the legal types, or ``None`` when its options convert it."""
    member = _split_none(annotation)[0][0]
    is_item = get_origin(member) in (list, set, dict)
    held = _split_none(get_args(member)[-1])[0] if is_item else (member,)
    if len(held) > 1 or not is_custom_class(held[0]):
        return _VALUE_OBJECT
    given = item_options if is_item else options
    missing = [option for option in _CONVERSION_OPTIONS if option not in given]
    if not missing:
        return None
    if len(missing) == 1:
        (present,) = set(_CONVERSION_OPTIONS) - set(missing)
        return (
            f"Its `field()` sets `{present}` and no `{missing[0]}`. Set "
            f"`{missing[0]}` too."
        )
    return _VALUE_OBJECT if is_item else _VALUE_OBJECT_OR_CONVERSION


def is_custom_class(annotation: Any) -> bool:
    """Return whether ``annotation`` is a class that is a field type only with a converter and a serializer.

    It returns ``False`` for a Pydantic type, for an Enum and for a class that
    ``isinstance`` cannot test, such as a ``TypedDict``.
    """
    return (
        isinstance(annotation, type)
        and not get_args(annotation)
        and _value_advice(annotation, allow_collection=True) == _VALUE_OBJECT
        and _is_testable(annotation)
    )


def _is_testable(cls: type) -> bool:
    try:
        isinstance(None, cls)
    except TypeError:
        return False
    return True


def check_conversion_callable(owner: str, name: str, option: str, value: Any) -> None:
    """Raise when ``value``, the field's ``converter`` or ``serializer``, cannot return a value from a plain call.

    Raises:
        IncorrectUsageError: ``value`` is not callable, or it is an
            ``async def`` or a generator function.
    """
    subject = f"Field `{name}` of `{owner}` declares `{option}`"
    if not callable(value):
        raise IncorrectUsageError(
            f"{subject} as {value!r}, which is not callable. Pass a function that "
            f"takes one value and returns one."
        )
    called = value
    while isinstance(called, functools.partial):
        called = called.func
    # ``inspect`` reads the flags of a function, and a callable object keeps its
    # function in the ``__call__`` of its class.
    call_method = inspect.getattr_static(type(called), "__call__")
    if any(
        is_kind(function)
        for function in (called, call_method)
        for is_kind in _DEFERRED_FUNCTIONS
    ):
        raise IncorrectUsageError(
            f"{subject} as `{callable_name(value)}`, which is an `async def` or a "
            f"generator function. Pass a plain function that returns the value."
        )


# A call of one of these returns a coroutine or a generator in place of the value.
_DEFERRED_FUNCTIONS = (
    inspect.iscoroutinefunction,
    inspect.isgeneratorfunction,
    inspect.isasyncgenfunction,
)


def read_stored_type(owner: str, name: str, serializer: Callable[..., Any]) -> Any:
    """Return the type a field's ``serializer`` returns, from its return annotation.

    Raises:
        IncorrectUsageError: The serializer has no return annotation, an
            annotation of it does not evaluate, or the annotation is neither a
            scalar type nor a free-form JSON form.
    """
    subject = (
        f"Field `{name}` of `{owner}` declares the serializer "
        f"`{callable_name(serializer)}`"
    )
    try:
        returned = return_annotation(serializer)
    except Exception as exc:  # An annotation is user code, which can raise any error.
        raise IncorrectUsageError(
            f"{subject}, and its annotations raise `{type(exc).__name__}`: {exc}. "
            f"Import or declare each name before the class that holds the field."
        ) from exc
    if returned is None:
        raise IncorrectUsageError(
            f"{subject}, which has no return annotation. Pass a function with a "
            f"return annotation that names the stored type, such as `-> str`."
        )
    if not _is_stored_type(returned):
        raise IncorrectUsageError(
            f"{subject}, whose return annotation is `{_shown(returned)}`. A "
            f"serializer returns a scalar type such as `str`, `int` or "
            f"`Decimal`, or `dict[str, Any]`, `list[Any]`, "
            f"`list[dict[str, Any]]` or `dict[str, Any] | list[Any]` for "
            f"free-form JSON."
        )
    return returned


def _is_stored_type(annotation: Any) -> bool:
    members, accepts_none = _split_none(annotation)
    if accepts_none:
        return False
    if len(members) > 1:
        return _is_json_union(members)
    return (
        any(annotation is scalar for scalar in _SCALARS)
        or _is_json_dict(annotation)
        or _is_json_list(annotation)
    )


# The kinds whose fields hold no entity or aggregate, with the phrase that
# names each kind in a message.
_DATA_KINDS = {
    DomainObjects.COMMAND: "A command",
    DomainObjects.EVENT: "An event",
    DomainObjects.VALUE_OBJECT: "A value object",
    DomainObjects.PROJECTION: "A projection",
    DomainObjects.QUERY: "A query",
    DomainObjects.PROCESS_MANAGER: "A process manager",
}


def check_element_reference(owner: str, kind: Any, name: str, annotation: Any) -> None:
    """Raise when ``annotation`` names an entity or aggregate that an element of ``kind`` cannot hold.

    The check reads the whole annotation: a union, ``Annotated[...]``, each
    type argument, the argument list of a ``Callable``, the base type of a
    ``NewType`` and the value of a ``type`` statement, and skips a
    ``ClassVar``. An aggregate or an entity holds a child entity and no
    aggregate. A command, an event, a value object, a projection, a query and
    a process manager hold neither. A quoted name passes, and
    ``Domain.init()`` checks it once it resolves.

    Raises:
        IncorrectUsageError: The annotation names a refused class. The
            message names the class, the field and the form to write.
    """
    if _is_class_variable(annotation):
        return
    for found in _element_classes(annotation, ()):
        subject = f"names the {_kind_word(found)} `{found.__name__}`"
        is_aggregate = getattr(found, "element_type", None) == DomainObjects.AGGREGATE
        if is_aggregate and (
            kind in _ENTITY_KINDS or kind == DomainObjects.PROCESS_MANAGER
        ):
            raise IncorrectUsageError(
                _identifier_message(owner, name, subject, found.__name__)
            )
        if kind in _DATA_KINDS:
            raise IncorrectUsageError(_value_object_message(owner, kind, name, subject))


def check_annotations_beside(
    cls: type, annotations: Mapping[str, Any], names: Iterable[str]
) -> None:
    """Raise when the annotation written beside a field function, such as ``item: Item | None = ValueObject(Address)``, names an entity or aggregate ``cls`` cannot hold.

    ``names`` lists the fields that a field function declares. A name with no
    entry in ``annotations`` has no annotation to check.

    Raises:
        IncorrectUsageError: As ``check_element_reference`` raises.
    """
    kind = getattr(cls, "element_type", None)
    for name in names:
        if name in annotations:
            check_element_reference(cls.__name__, kind, name, annotations[name])


def refuse_association_field(owner: str, kind: Any, name: str, value: Any) -> None:
    """Raise when ``value`` is a ``HasOne``, ``HasMany`` or ``Reference`` field on an element of ``kind`` that holds no entity or aggregate.

    On a process manager, a ``Reference`` gets the identifier advice and the
    other fields the value object advice. On the other kinds that hold
    neither, every association field gets the value object advice.

    Raises:
        IncorrectUsageError: ``value`` is an association field and ``kind``
            is a command, an event, a value object, a projection, a query or
            a process manager.
    """
    if kind not in _DATA_KINDS or not isinstance(value, (Association, Reference)):
        return
    target = value.to_cls
    target_name = target if isinstance(target, str) else target.__name__
    subject = f"is a `{type(value).__name__}` field of `{target_name}`"
    if kind == DomainObjects.PROCESS_MANAGER and isinstance(value, Reference):
        raise IncorrectUsageError(
            _identifier_message(owner, name, subject, target_name)
        )
    raise IncorrectUsageError(_value_object_message(owner, kind, name, subject))


def _identifier_message(owner: str, name: str, subject: str, target: str) -> str:
    held = "its own aggregate" if target == owner else "another aggregate"
    return (
        f"Field `{name}` of `{owner}` {subject}. A field holds {held} only by "
        f"its identifier. Declare a field that holds the identifier of "
        f"`{target}` in its place."
    )


def _value_object_message(owner: str, kind: Any, name: str, subject: str) -> str:
    return (
        f"Field `{name}` of `{owner}` {subject}. {_DATA_KINDS[kind]} holds no "
        f"entity or aggregate. Declare a value object with the fields "
        f"`{owner}.{name}` needs, and use it as the type."
    )


def _kind_word(element: type) -> str:
    return (
        "aggregate"
        if getattr(element, "element_type", None) == DomainObjects.AGGREGATE
        else "entity"
    )


def _is_class_variable(annotation: Any) -> bool:
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return annotation is ClassVar or get_origin(annotation) is ClassVar


def _element_classes(annotation: Any, seen: tuple[Any, ...]) -> list[type]:
    """Return each entity or aggregate class that ``annotation`` names, in the order written.

    ``seen`` holds the ``type`` statements already expanded, so an alias
    built from itself stops.
    """
    if _is_entity(annotation):
        return [annotation]
    if isinstance(annotation, list):
        # The argument list of ``Callable[[Item], None]``.
        return [found for arg in annotation for found in _element_classes(arg, seen)]
    if isinstance(annotation, typing.NewType):
        return _element_classes(annotation.__supertype__, seen)
    if isinstance(annotation, typing.TypeAliasType):
        if annotation in seen:
            return []
        try:
            value = annotation.__value__
        except Exception:  # noqa: BLE001 - the field reader reports a value that raises
            return []
        return _element_classes(value, (*seen, annotation))
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Annotated:
        # The metadata after the type is not a type.
        args = args[:1]
    elif isinstance(origin, typing.TypeAliasType):
        args = (origin, *args)
    return [found for arg in args for found in _element_classes(arg, seen)]


def refuse_pydantic_default(owner: str, name: str, annotation: Any) -> None:
    """Raise for a field whose default is a Pydantic ``Field(...)``.

    Raises:
        IncorrectUsageError: Always.
    """
    advice = _element_advice(annotation)
    raise IncorrectUsageError(
        f"Field `{name}` of `{owner}` has a Pydantic `Field(...)` default, and "
        f"no Pydantic name is legal on a domain field. {advice or _FIELD_CALL}"
    )


def _element_advice(annotation: Any) -> str | None:
    """Return the advice for an entity or aggregate annotation, alone or with ``| None``, that carries options Protean does not read, or ``None`` for any other annotation."""
    members, accepts_none = _split_none(annotation)
    if len(members) != 1 or not _is_entity(element := members[0]):
        return None
    if element.element_type == DomainObjects.AGGREGATE:
        return "A field holds another aggregate only by its identifier."
    written = f"{element.__name__} | None" if accepts_none else element.__name__
    return f"Write `{written}` and state its rules in `field(...)`."


# A dotted module path before a name, such as ``typing.`` or ``shop.orders.``.
_MODULE_PREFIX = re.compile(r"(?<![\w.'\"])(?:[A-Za-z_]\w*\.)+(?=[A-Za-z_])")


def _shown(annotation: Any) -> str:
    if isinstance(annotation, type) and not get_args(annotation):
        return annotation.__name__
    return _MODULE_PREFIX.sub("", repr(annotation))


def _is_union(annotation: Any) -> bool:
    origin = get_origin(annotation)
    return origin is Union or origin is types.UnionType


def _split_none(annotation: Any) -> tuple[list[Any], bool]:
    """Return the members of ``annotation`` other than ``None``, and whether it held ``None``."""
    if not _is_union(annotation):
        return [annotation], False
    members = get_args(annotation)
    return [m for m in members if m is not _NONE], _NONE in members


def _is_json_dict(annotation: Any) -> bool:
    return get_origin(annotation) is dict and get_args(annotation) == (str, Any)


def _is_json_list(annotation: Any) -> bool:
    if get_origin(annotation) is not list:
        return False
    args = get_args(annotation)
    return args == (Any,) or (len(args) == 1 and _is_json_dict(args[0]))


def _is_json_union(members: list[Any]) -> bool:
    return (
        len(members) == 2
        and any(_is_json_dict(m) for m in members)
        and any(get_origin(m) is list and get_args(m) == (Any,) for m in members)
    )


def _is_entity(annotation: Any) -> bool:
    return (
        isinstance(annotation, type)
        and getattr(annotation, "element_type", None) in _ENTITY_KINDS
    )


def _is_value_object(annotation: Any) -> bool:
    return (
        isinstance(annotation, type)
        and getattr(annotation, "element_type", None) == DomainObjects.VALUE_OBJECT
    )


def _top_level_advice(annotation: Any) -> str | None:
    """Return the advice for a refused field annotation, or ``None`` when it is legal."""
    members, _ = _split_none(annotation)
    if len(members) > 1:
        if _is_json_union(members):
            return None
        return _union_advice(members)
    (member,) = members
    if get_origin(member) is Annotated:
        return _annotated_advice(member, _top_level_advice)
    if _is_json_dict(member) or _is_json_list(member):
        return None
    if _is_entity(member):
        return None
    return _value_advice(member, allow_collection=True)


def _union_advice(members: list[Any]) -> str:
    if Any in members:
        return _any_advice()
    return "A field holds one type. Write one type, or declare a value object."


def _any_advice() -> str:
    return (
        "Write a type from the legal list, or `dict[str, Any] | list[Any]` "
        "for free-form JSON."
    )


def _annotated_advice(
    annotation: Any, judge: Callable[[Any], str | None]
) -> str | None:
    """Judge ``Annotated[X, ...]`` by ``X``, then refuse any metadata on a legal ``X``.

    Protean writes ``Annotated[<value object>, _DescriptorRefusesDict(), ...]`` for
    a ``ValueObject(...)`` descriptor, and that form passes when ``X`` is a value
    object or a name that does not resolve, with or without ``| None``. It adds
    ``_RefusesDict()`` to an annotation that holds a value object, and that form
    is as legal as ``X``.
    """
    inner, *metadata = get_args(annotation)
    members, _ = _split_none(inner)
    if any(isinstance(item, _DescriptorRefusesDict) for item in metadata) and all(
        _is_value_object(m) or isinstance(m, (str, ForwardRef)) for m in members
    ):
        return None
    advice = judge(inner)
    if advice is not None or all(type(item) is _RefusesDict for item in metadata):
        return advice
    return (
        "An `Annotated[...]` annotation carries rules Protean does not read. "
        f"{_element_advice(inner) or _FIELD_CALL}"
    )


def _value_advice(annotation: Any, *, allow_collection: bool) -> str | None:
    """Return the advice for a field or item type, or ``None`` when it is legal.

    A collection is legal only when ``allow_collection`` is set, at the top of
    a field.
    """
    if isinstance(annotation, (str, ForwardRef)):
        # A name that does not resolve at class creation passes.
        return None
    if annotation is Any:
        return _any_advice()
    if get_origin(annotation) is Annotated:
        return _annotated_advice(
            annotation,
            lambda inner: _value_advice(inner, allow_collection=allow_collection),
        )
    origin = get_origin(annotation) or annotation
    if origin in (list, set, dict, frozenset, tuple):
        if not allow_collection:
            return f"A collection does not hold a collection. {_VALUE_OBJECT}"
        return _collection_advice(annotation, origin)
    return _single_type_advice(annotation)


def _collection_advice(annotation: Any, origin: Any) -> str | None:
    args = get_args(annotation)
    if origin is frozenset:
        return "Write `set[T]`."
    if origin is tuple:
        return "Write `list[T]`, or declare a value object for a fixed set of parts."
    if not args:
        return _bare_collection_advice(origin)
    if origin is dict:
        return _dict_advice(args)
    if len(args) != 1:
        return "Write `list[T]`." if origin is list else "Write `set[T]`."
    return _item_advice(args[0], in_list=origin is list)


def _bare_collection_advice(origin: Any) -> str:
    if origin is dict:
        return "Write `dict[str, T]`, or `dict[str, Any]` for free-form JSON."
    if origin is list:
        return "Write `list[T]`, or `list[Any]` for free-form JSON."
    return "Write `set[T]`."


def _dict_advice(args: tuple[Any, ...]) -> str | None:
    if len(args) != 2:
        return "Write `dict[str, T]`."
    key, value = args
    if key is not str:
        return "A dict's key is `str`. Write `dict[str, T]`."
    if _is_entity(child := _split_none(value)[0][0]):
        return _child_list_advice("A collection of child entities is a list.", child)
    return _item_advice(value, in_list=False)


def _item_advice(item: Any, *, in_list: bool) -> str | None:
    """Return the advice for a collection item, or ``None`` when it is legal."""
    members, accepts_none = _split_none(item)
    if len(members) > 1:
        return _union_advice(members)
    (member,) = members
    if _is_entity(member):
        if not in_list:
            return _child_list_advice(
                "A collection of child entities is a list.", member
            )
        if accepts_none:
            return _child_list_advice(
                "A list of child entities holds no `None`.", member
            )
        return None
    return _value_advice(member, allow_collection=False)


def _child_list_advice(reason: str, child: Any) -> str:
    return f"{reason} Write `list[{getattr(child, '__name__', child)}]`."


def _single_type_advice(annotation: Any) -> str | None:
    """Return the advice for a type that is not a collection or a union."""
    if any(annotation is scalar for scalar in _SCALARS):
        return None
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return _enum_advice(annotation)
    if _is_value_object(annotation) or _is_entity(annotation):
        return None
    return _refused_type_advice(annotation)


def _enum_advice(enum_cls: type[Enum]) -> str | None:
    if enum_value_type(enum_cls) is not None:
        return None
    kinds = {type(member.value) for member in enum_cls.__members__.values()}
    if not kinds:
        return f"`{enum_cls.__name__}` has no members. {_ENUM_VALUES}"
    if len(kinds) == 1:
        (kind,) = kinds
        return (
            f"The values of `{enum_cls.__name__}` are `{kind.__name__}`. {_ENUM_VALUES}"
        )
    return f"The values of `{enum_cls.__name__}` mix types. {_ENUM_VALUES}"


def _refused_type_advice(annotation: Any) -> str:
    origin = get_origin(annotation)
    if origin is Literal:
        return "Write the value type and list the values in `field(choices=[...])`."
    if annotation is None or annotation is _NONE:
        return "Write the type of the value, with `| None` when it may be empty."
    if origin is Final:
        return f"Write the type, `{_shown(get_args(annotation)[0])}`, without `Final`."
    if isinstance(annotation, dataclasses.InitVar):
        return f"Write the type, `{_shown(annotation.type)}`, without `InitVar`."
    if isinstance(annotation, typing.NewType):
        return f"Write the base type, `{_shown(annotation.__supertype__)}`."
    if isinstance(annotation, typing.TypeAliasType) and not annotation.__type_params__:
        # A ``type`` statement with no type parameters is a shared type, which
        # the field reader expands only in these positions.
        return (
            f"Use the shared type `{annotation.__name__}` alone, with `| None`, "
            f"as the item of a `list` or a `set`, or as the value of a `dict`, "
            f"in a field the element class declares."
        )
    alias = annotation if isinstance(annotation, typing.TypeAliasType) else origin
    if isinstance(alias, typing.TypeAliasType):
        return f"Write the alias's value, `{_shown(alias.__value__)}`, on the field."
    # ``Self``, ``NoReturn`` and the other special forms.
    if isinstance(annotation, typing._SpecialForm):
        return "Write the type the field holds."
    module = getattr(annotation, "__module__", "") or ""
    if module == "pydantic" or module.startswith("pydantic."):
        return "Write `str`, and check the format in the domain."
    return _VALUE_OBJECT
