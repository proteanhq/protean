"""Shared enums, clocks and the helpers that build and clone domain element classes.

Definitions in this module should depend on other modules as little as possible.
"""

import contextlib
import functools
import importlib.metadata
import inspect
import keyword
import logging
import re
import types
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    ClassVar,
    NoReturn,
    Protocol,
    cast,
    get_args,
    get_origin,
    override,
    runtime_checkable,
)
from uuid import UUID, uuid4

from pydantic import BaseModel, BeforeValidator
from pydantic import Field as PydanticField
from pydantic.fields import FieldInfo

from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.utils.container import Options, OptionsMixin
from protean.utils.globals import current_domain
from protean.utils.reflection import _FIELDS, _ID_FIELD_NAME

if TYPE_CHECKING:
    from protean.utils.container import Element

logger = logging.getLogger(__name__)


class IdentityStrategy(Enum):
    """The way Protean generates an aggregate or entity identity."""

    UUID = "uuid"
    FUNCTION = "function"


class IdentityType(Enum):
    """The Python type of a generated identity."""

    INTEGER = "integer"
    STRING = "string"
    UUID = "uuid"


class Processing(Enum):
    """Whether Protean processes messages in the same call or in the async server."""

    SYNC = "sync"
    ASYNC = "async"


def ensure_utc_aware(dt: datetime) -> datetime:
    """Return *dt* with UTC as its timezone when it has none, and unchanged otherwise.

    A database adapter can return a naive datetime for a value stored as
    UTC-aware.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _utc_datetime(v: Any) -> Any:
    """Return a datetime as UTC-aware, reading a naive one as UTC.

    An aware datetime is converted to UTC, which also replaces pydantic-core's
    ``TzInfo`` with ``datetime.UTC``. Any other value is returned unchanged.

    Raises:
        ValueError: The value falls outside the ``datetime`` range once
            converted to UTC.
    """
    if not isinstance(v, datetime):
        return v
    # A tzinfo whose ``utcoffset()`` is ``None`` also makes a naive datetime.
    if v.utcoffset() is None:
        return v.replace(tzinfo=UTC)
    try:
        return v.astimezone(UTC)
    except OverflowError:
        raise ValueError(
            f"{v.isoformat()} is outside the supported datetime range in UTC"
        ) from None


def _utc_datetime_each(v: Any) -> Any:
    """Apply :func:`_utc_datetime` to each datetime in a list, nested or not.

    A value that is not a list is returned unchanged.
    """
    if not isinstance(v, list):
        return v
    return [
        _utc_datetime_each(item) if isinstance(item, list) else _utc_datetime(item)
        for item in v
    ]


class _TypeMatcher:
    """Compare equal to any instance of *expected_type*, for mock call assertions.

    Example: ``mocked.assert_called_once_with(_TypeMatcher(TargetCls))``.
    """

    def __init__(self, expected_type: type[Any]) -> None:
        self.expected_type = expected_type

    @override
    def __eq__(self, other: object) -> bool:
        return isinstance(other, self.expected_type)


def _utcnow_func() -> datetime:
    return datetime.now(UTC)


@runtime_checkable
class Clock(Protocol):
    """A source of the current time.

    Every :class:`~protean.domain.Domain` holds one on ``domain.clock``, and
    :class:`SystemClock` is the default. A test can set a stub clock to freeze
    time. Deadline, lock and retry-backoff boundaries then become deterministic
    without a patch of the module-level ``datetime``.
    """

    def now(self) -> datetime:
        """Return the current time as a timezone-aware UTC datetime."""
        ...


class SystemClock:
    """The default :class:`Clock`, which reads the system time."""

    def now(self) -> datetime:
        """Return the system time as a timezone-aware UTC datetime."""
        return datetime.now(UTC)


def get_version() -> str:
    """Return the installed Protean version."""
    return importlib.metadata.version("protean")


def _fully_qualified_name(cls: type) -> str:
    """Return the module and qualified name of *cls*, joined by a dot."""
    return f"{cls.__module__}.{cls.__qualname__}"


fqn = _fully_qualified_name


def _callable_qualname(fn: Callable[..., Any]) -> str:
    """Return ``module.qualname`` for a function or method.

    A ``functools.partial`` is named after the function it wraps. Any other
    callable object without its own ``__qualname__`` (a class instance with
    ``__call__``) is named by its class.
    """
    if isinstance(fn, functools.partial):
        return f"functools.partial({_callable_qualname(fn.func)})"
    qualname = getattr(fn, "__qualname__", None)
    if not isinstance(qualname, str):
        return _fully_qualified_name(type(fn))
    module = getattr(fn, "__module__", None) or type(fn).__module__
    return f"{module}.{qualname}"


def _convert_str_values_to_list(value: Any) -> list[Any]:
    if not value:
        return []
    elif isinstance(value, str):
        return [value]
    else:
        return list(value)


def _refuse_positional(cls: type) -> NoReturn:
    """Raise ``TypeError`` naming ``cls`` and the keyword merge form."""
    raise TypeError(
        f"{cls.__name__} takes keyword arguments only. "
        f"Build it from a dict of values as {cls.__name__}(**(template | {{...}}))."
    )


def _ensure_template_dict(template: object) -> None:
    """Raise ``TypeError`` if ``template`` is not a dict.

    The update path (``_update_data`` and ``DAO.update``) accepts dicts of
    changes as positional arguments.
    """
    if not isinstance(template, dict):
        raise TypeError(
            f"Positional argument {template} passed must be a dict. "
            f"This argument holds the changes to apply."
        )


def _ensure_from_dict_input(cls: type, data: object) -> None:
    """Raise ``TypeError`` naming ``cls`` and the type of ``data`` if ``data`` is not a dict."""
    if not isinstance(data, dict):
        raise TypeError(
            f"{cls.__name__}.from_dict() takes a dict, "
            f"but received {type(data).__name__}."
        )


class DomainObjects(StrEnum):
    """The kind of a domain element, as the ``element_type`` of its class."""

    AGGREGATE = "AGGREGATE"
    APPLICATION_SERVICE = "APPLICATION_SERVICE"
    COMMAND = "COMMAND"
    COMMAND_HANDLER = "COMMAND_HANDLER"
    DATABASE_MODEL = "DATABASE_MODEL"
    DOMAIN_SERVICE = "DOMAIN_SERVICE"
    ENTITY = "ENTITY"
    EVENT = "EVENT"
    EVENT_HANDLER = "EVENT_HANDLER"
    EVENT_SOURCED_REPOSITORY = "EVENT_SOURCED_REPOSITORY"
    PROCESS_MANAGER = "PROCESS_MANAGER"
    PROJECTION = "PROJECTION"
    PROJECTOR = "PROJECTOR"
    QUERY = "QUERY"
    QUERY_HANDLER = "QUERY_HANDLER"
    REPOSITORY = "REPOSITORY"
    SUBSCRIBER = "SUBSCRIBER"
    UPCASTER = "UPCASTER"
    VALUE_OBJECT = "VALUE_OBJECT"


# The kinds of element each element type may name in ``part_of``. Factories
# check a class target at registration, except the repository factory, which
# keeps its own check. For the element types that accept a string target, the
# resolver resolves it against the same kinds at ``domain.init()``.
PART_OF_KINDS: dict[DomainObjects, tuple[DomainObjects, ...]] = {
    DomainObjects.APPLICATION_SERVICE: (DomainObjects.AGGREGATE,),
    DomainObjects.COMMAND: (DomainObjects.AGGREGATE, DomainObjects.PROCESS_MANAGER),
    DomainObjects.COMMAND_HANDLER: (DomainObjects.AGGREGATE,),
    DomainObjects.DATABASE_MODEL: (
        DomainObjects.AGGREGATE,
        DomainObjects.ENTITY,
        DomainObjects.PROJECTION,
    ),
    DomainObjects.ENTITY: (DomainObjects.AGGREGATE, DomainObjects.ENTITY),
    DomainObjects.EVENT: (DomainObjects.AGGREGATE, DomainObjects.PROCESS_MANAGER),
    DomainObjects.EVENT_HANDLER: (DomainObjects.AGGREGATE,),
    DomainObjects.EVENT_SOURCED_REPOSITORY: (DomainObjects.AGGREGATE,),
    DomainObjects.QUERY: (DomainObjects.PROJECTION,),
    DomainObjects.QUERY_HANDLER: (DomainObjects.PROJECTION,),
    DomainObjects.REPOSITORY: (DomainObjects.AGGREGATE,),
    DomainObjects.VALUE_OBJECT: (DomainObjects.AGGREGATE,),
}

_ELEMENT_KINDS = frozenset(kind.value for kind in DomainObjects)


def _kind_label(kind: DomainObjects) -> str:
    return kind.value.replace("_", " ").title()


def _with_article(label: str) -> str:
    return f"{'an' if label[0] in 'AEIOU' else 'a'} {label}"


def _describe_part_of_target(part_of: Any) -> str:
    if not isinstance(part_of, type):
        return "is not a class"
    target_kind = getattr(part_of, "element_type", None)
    if isinstance(target_kind, str) and target_kind in _ELEMENT_KINDS:
        return f"is {_with_article(_kind_label(DomainObjects(target_kind)))}"
    return "is not a domain element"


def _is_abstract_owner(part_of: type) -> bool:
    return bool(getattr(getattr(part_of, "meta_", None), "abstract", False)) or (
        not hasattr(part_of, _ID_FIELD_NAME)
    )


def _check_part_of_kind(element_cls: type[OptionsMixin]) -> None:
    """Raise ``IncorrectUsageError`` when a class ``part_of`` names the wrong kind.

    A missing ``part_of`` is left to the factory's own check. A string
    ``part_of`` is skipped here: elements that accept one check it when it
    resolves during ``Domain.init()``. An entity also cannot belong to an
    abstract owner or a base class such as ``BaseAggregate``: its reference
    field needs the owner's identity field.
    """
    part_of = element_cls.meta_.part_of
    if part_of is None or isinstance(part_of, str):
        return

    element_type = DomainObjects(getattr(element_cls, "element_type"))
    allowed = PART_OF_KINDS[element_type]
    if isinstance(part_of, type) and getattr(part_of, "element_type", None) in allowed:
        if element_type != DomainObjects.ENTITY or not _is_abstract_owner(part_of):
            return
        target_text = "is abstract"
    else:
        target_text = _describe_part_of_target(part_of)

    allowed_labels = [_with_article(_kind_label(kind)) for kind in allowed]
    allowed_text = (
        allowed_labels[0]
        if len(allowed_labels) == 1
        else f"{', '.join(allowed_labels[:-1])} or {allowed_labels[-1]}"
    )
    target_name = part_of.__name__ if isinstance(part_of, type) else repr(part_of)

    raise IncorrectUsageError(
        f"{_kind_label(element_type)} `{element_cls.__name__}` can only be "
        f"associated with {allowed_text}; `{target_name}` {target_text}"
    )


_MESSAGE_INVARIANT_HINT = (
    "Express rules on a command's or event's data with field constraints and "
    "`validators=[...]`."
)

# The kinds that reject ``@invariant`` methods, each with the hint the error adds.
_INVARIANT_FREE_KINDS: dict[DomainObjects, str] = {
    DomainObjects.COMMAND: _MESSAGE_INVARIANT_HINT,
    DomainObjects.EVENT: _MESSAGE_INVARIANT_HINT,
    DomainObjects.QUERY: "",
    DomainObjects.PROJECTION: "",
}


def _reject_invariants(cls: type, element_type: str) -> None:
    """Raise ``IncorrectUsageError`` when *cls* or a base class has an ``@invariant`` method.

    The check applies only when *element_type* is a command, event, query or
    projection.
    """
    if element_type not in _INVARIANT_FREE_KINDS:
        return
    kind = DomainObjects(element_type)
    # The scan reads class dicts the way ``BaseEntity._discover_invariants`` does.
    for klass in cls.__mro__:
        for name, attr in vars(klass).items():
            # ``classmethod`` and ``staticmethod`` hide the marker on the wrapped function.
            if isinstance(attr, (classmethod, staticmethod)):
                attr = attr.__func__
            if callable(attr) and hasattr(attr, "_invariant"):
                message = (
                    f"{_kind_label(kind)} `{cls.__name__}` declares invariant "
                    f"`{name}`, but invariants run only on aggregates, entities, "
                    "value objects and domain services."
                )
                hint = _INVARIANT_FREE_KINDS[kind]
                raise IncorrectUsageError(f"{message} {hint}" if hint else message)


_INVARIANT_STAGES = ("pre", "post")


def _invariant_stage(attr: Any) -> str | None:
    """Return the stage of an ``@invariant`` method, or ``None`` for any other attribute."""
    # ``classmethod`` and ``staticmethod`` hide the marker on the wrapped function.
    if isinstance(attr, (classmethod, staticmethod)):
        attr = attr.__func__
    if not callable(attr):
        return None
    stage = getattr(attr, "_invariant", None)
    # A ``MagicMock`` answers every attribute, so only a known stage counts.
    return stage if stage in _INVARIANT_STAGES else None


def _is_framework_method(klass: type, attr: Any) -> bool:
    """Return whether the method *attr* of *klass* is defined in Protean or pydantic."""
    if isinstance(attr, (classmethod, staticmethod)):
        attr = attr.__func__
    # A ``clone_class`` copy lives in ``protean.utils``, but its methods keep
    # the module of the class they were written in.
    module = getattr(attr, "__module__", None) or klass.__module__
    return module.startswith(("protean.", "pydantic."))


def _check_invariant(klass: type, name: str, attr: Any, plain: dict[str, type]) -> None:
    """Raise ``IncorrectUsageError`` when the invariant *name* of *klass* is misdeclared.

    Raises:
        IncorrectUsageError: The invariant is a ``classmethod`` or
            ``staticmethod``, or a plain method in *plain* shadows it.
    """
    # ``@invariant`` above ``@classmethod`` hides the descriptor under
    # ``__wrapped__``.
    inner = inspect.unwrap(
        attr, stop=lambda f: isinstance(f, (classmethod, staticmethod))
    )
    if isinstance(inner, (classmethod, staticmethod)):
        raise IncorrectUsageError(
            f"`{klass.__name__}.{name}` is a {type(inner).__name__}. An "
            "invariant must be an instance method."
        )
    if name in plain:
        raise IncorrectUsageError(
            f"`{plain[name].__name__}.{name}` shadows the invariant "
            f"`{name}` of `{klass.__name__}` with a plain method. Mark "
            f"`{name}` with `@invariant.pre` or `@invariant.post` to "
            "replace the inherited invariant."
        )


def _record_invariants(
    klass: type,
    found: dict[str, dict[str, Callable[..., Any]]],
    seen: set[str],
    plain: dict[str, type],
) -> None:
    """Add each method *klass* defines under a name not in *seen* to *found* or *plain*.

    The plain methods defined in Protean and pydantic are skipped.

    Raises:
        IncorrectUsageError: *klass* declares an invariant named in *plain*, or
            declares an invariant as a ``classmethod`` or ``staticmethod``.
    """
    for name, attr in vars(klass).items():
        if name.startswith("__") and name.endswith("__"):
            continue
        stage = _invariant_stage(attr)
        if stage is not None:
            _check_invariant(klass, name, attr, plain)
        if name in seen:
            continue
        if stage is not None:
            seen.add(name)
            found[stage][name] = attr
        elif (
            callable(attr) or isinstance(attr, (classmethod, staticmethod))
        ) and not _is_framework_method(klass, attr):
            seen.add(name)
            plain[name] = klass


def _register_invariants(
    cls: type, registry: dict[str, dict[str, Callable[..., Any]]]
) -> None:
    """Fill *registry* with the ``@invariant`` methods of *cls*, by stage and name.

    The most derived method of each name decides, whether it is an
    ``@invariant`` method or a plain one. An ``@invariant`` method replaces an
    inherited invariant of the same name under its own stage. Attributes that
    are not methods, and the plain methods defined in Protean and pydantic,
    are skipped.

    Raises:
        IncorrectUsageError: A plain method shadows an inherited invariant, or
            an invariant is a ``classmethod`` or ``staticmethod``.
    """
    found: dict[str, dict[str, Callable[..., Any]]] = {
        stage: {} for stage in _INVARIANT_STAGES
    }
    seen: set[str] = set()
    # Maps the name of each plain method to the class that defines it.
    plain: dict[str, type] = {}
    for klass in cls.__mro__:
        _record_invariants(klass, found, seen, plain)

    # Each stage gets a new dict, so a ``_run_invariants`` call that iterates
    # the old one in another thread sees no change in size.
    registry.update(found)


def _rebuild_function_with_new_class_cell(
    func: Callable[..., Any] | None,
    new_cls: type,
    original_cls: type,
) -> types.FunctionType | None:
    """Return a copy of *func* whose ``__class__`` cell points to *new_cls*.

    A method that calls zero-argument ``super()`` reads the class that defined it
    from a ``__class__`` closure cell (PEP 3135). A class rebuilt with ``type()``
    copies the method with a cell that still points to *original_cls*. The copy
    keeps the docstring and other metadata of *func*. When ``__qualname__`` starts
    with the qualified name of *original_cls*, the copy replaces that prefix with
    the qualified name of *new_cls*.

    Returns:
        The rebuilt function, or ``None`` when *func* needs no change.
    """
    if func is None or not isinstance(func, types.FunctionType):
        return None

    freevars = func.__code__.co_freevars
    if "__class__" not in freevars:
        return None

    closure = func.__closure__
    # Python refuses to build a function whose code has free variables
    # without a closure tuple, so this assert only narrows the type.
    assert closure is not None

    idx = freevars.index("__class__")

    try:
        current_value = closure[idx].cell_contents
    except ValueError:
        # Cell is empty.
        return None

    if current_value is not original_cls:
        return None

    new_closure = tuple(
        types.CellType(new_cls) if i == idx else cell for i, cell in enumerate(closure)
    )

    new_func = types.FunctionType(
        func.__code__,
        func.__globals__,
        func.__name__,
        func.__defaults__,
        new_closure,
    )
    new_func.__kwdefaults__ = func.__kwdefaults__
    new_func.__dict__.update(func.__dict__)
    new_func.__module__ = func.__module__
    new_func.__doc__ = func.__doc__
    new_func.__annotations__ = func.__annotations__

    old_qualname = func.__qualname__
    old_prefix = original_cls.__qualname__ + "."
    if old_qualname.startswith(old_prefix):
        new_func.__qualname__ = (
            new_cls.__qualname__ + "." + old_qualname[len(old_prefix) :]
        )
    else:
        new_func.__qualname__ = old_qualname

    return new_func


def _fix_function_class_cell(
    attr_value: object,
    new_cls: type,
    original_cls: type,
) -> object | None:
    """Return a copy of *attr_value* with ``__class__`` cells that point to *new_cls*.

    It handles plain functions, ``classmethod``, ``staticmethod`` and
    ``property``. It returns ``None`` for any other attribute, and for one
    that needs no change.
    """
    if isinstance(attr_value, (classmethod, staticmethod)):
        fixed = _rebuild_function_with_new_class_cell(
            attr_value.__func__, new_cls, original_cls
        )
        if fixed is not None:
            return type(attr_value)(fixed)
        return None

    if isinstance(attr_value, property):
        changed = False
        fget, fset, fdel = attr_value.fget, attr_value.fset, attr_value.fdel

        fixed_fget = _rebuild_function_with_new_class_cell(fget, new_cls, original_cls)
        if fixed_fget is not None:
            fget, changed = fixed_fget, True

        fixed_fset = _rebuild_function_with_new_class_cell(fset, new_cls, original_cls)
        if fixed_fset is not None:
            fset, changed = fixed_fset, True

        fixed_fdel = _rebuild_function_with_new_class_cell(fdel, new_cls, original_cls)
        if fixed_fdel is not None:
            fdel, changed = fixed_fdel, True

        if changed:
            return property(fget, fset, fdel, attr_value.__doc__)
        return None

    if isinstance(attr_value, types.FunctionType):
        return _rebuild_function_with_new_class_cell(attr_value, new_cls, original_cls)

    return None


def _rebind_class_cells(new_cls: type, original_cls: type) -> None:
    """Rebind the ``__class__`` cells in the methods of *new_cls* to *new_cls*.

    ``_derive_element_class`` and ``clone_class`` rebuild a class with ``type()``.
    The copied methods keep ``__class__`` cells that point to *original_cls*.
    Those cells break zero-argument ``super()`` (PEP 3135).
    """
    for attr_name in list(vars(new_cls)):
        attr_value = vars(new_cls)[attr_name]
        fixed = _fix_function_class_cell(attr_value, new_cls, original_cls)
        if fixed is not None:
            # A C-extension or read-only descriptor can refuse the write.
            with contextlib.suppress(AttributeError, TypeError):
                type.__setattr__(new_cls, attr_name, fixed)


def _public_items(mapping: dict[str, Any]) -> list[tuple[str, Any]]:
    return [
        (name, value) for name, value in mapping.items() if not name.startswith("_")
    ]


def _field_info_is_identifier(value: Any) -> bool:
    if not isinstance(value, FieldInfo):
        return False
    extra = getattr(value, "json_schema_extra", None) or {}
    return isinstance(extra, dict) and bool(extra.get("identifier"))


# ``Identifier(identifier=True)`` as a string annotation, under
# ``from __future__ import annotations``.
_IDENTIFIER_KEYWORD = re.compile(r"\bidentifier\s*=\s*True\b")


def _string_annotation_is_identifier(annotation: Any) -> bool:
    return isinstance(annotation, str) and (
        '"identifier": True' in annotation
        or "'identifier': True" in annotation
        or _IDENTIFIER_KEYWORD.search(annotation) is not None
    )


def _annotated_is_identifier(annotation: Any) -> bool:
    """Return whether ``Annotated[...]`` metadata marks the field as the identifier.

    ``Annotated[str, field(identifier=True)]`` counts, so Protean adds no
    ``id`` over it, and class creation raises that form's own error.
    """
    from protean.fields.spec import FieldSpec, _FieldDeclaration  # noqa: PLC0415

    if get_origin(annotation) is not Annotated:
        return False
    return any(
        _field_info_is_identifier(arg)
        or (isinstance(arg, FieldSpec) and arg.identifier)
        or (isinstance(arg, _FieldDeclaration) and arg.options.get("identifier"))
        for arg in get_args(annotation)[1:]
    )


def _namespace_declares_identifier(
    new_dict: dict[str, Any], annots: dict[str, Any]
) -> bool:
    """Return whether the class namespace already declares an identifier field.

    The check skips names that start with an underscore.
    """
    from protean.fields.spec import FieldSpec, _FieldDeclaration  # noqa: PLC0415

    public_values = _public_items(new_dict)
    public_annots = _public_items(annots)

    if any(isinstance(v, FieldSpec) and v.identifier for _, v in public_values):
        return True
    if any(
        isinstance(v, _FieldDeclaration) and v.options.get("identifier")
        for _, v in public_values
    ):
        return True
    if any(isinstance(a, FieldSpec) and a.identifier for _, a in public_annots):
        return True
    return any(
        _string_annotation_is_identifier(annotation)
        or _annotated_is_identifier(annotation)
        or _field_info_is_identifier(new_dict.get(attr_name))
        for attr_name, annotation in public_annots
    )


def _declares_identifier(value: Any, annotation: Any) -> bool:
    """Return whether one field's class attribute or annotation marks it as the identifier."""
    from protean.fields.base import Field  # noqa: PLC0415
    from protean.fields.spec import FieldSpec, _FieldDeclaration  # noqa: PLC0415

    if isinstance(value, (FieldSpec, Field)):
        return value.identifier
    if isinstance(value, _FieldDeclaration):
        return bool(value.options.get("identifier"))
    if isinstance(annotation, FieldSpec):
        return annotation.identifier
    return (
        _string_annotation_is_identifier(annotation)
        or _annotated_is_identifier(annotation)
        or _field_info_is_identifier(value)
    )


def refuse_id_without_identifier_role(
    owner: str, namespace: Mapping[str, Any], annotations: Mapping[str, Any]
) -> None:
    """Raise when class ``owner`` declares a field named ``id`` that is not its identifier.

    ``namespace`` and ``annotations`` are the class's own attributes and
    annotations. A class that declares no ``id`` passes.

    Raises:
        IncorrectUsageError: The class declares ``id``, and the declaration
            does not set ``identifier=True`` or is a ``@computed`` method.
    """
    from protean.fields.base import Field  # noqa: PLC0415
    from protean.fields.computed import computed  # noqa: PLC0415
    from protean.fields.spec import FieldSpec, _FieldDeclaration  # noqa: PLC0415

    value = namespace.get("id")
    if isinstance(value, computed):
        raise IncorrectUsageError(computed_id_message(owner))
    annotation = annotations.get("id")
    if _is_class_var(annotation):
        return
    if "id" not in annotations and not isinstance(
        value, (FieldSpec, Field, _FieldDeclaration, FieldInfo)
    ):
        return
    if _declares_identifier(value, annotation):
        return
    raise IncorrectUsageError(id_without_identifier_role_message(owner))


def _is_class_var(annotation: Any) -> bool:
    if isinstance(annotation, str):
        return re.match(r"\s*(typing\.)?ClassVar\b", annotation) is not None
    return annotation is ClassVar or get_origin(annotation) is ClassVar


def id_without_identifier_role_message(owner: str) -> str:
    """Return the error text for class ``owner`` holding an ``id`` field that is not its identifier."""
    return (
        f"`{owner}` declares a field named `id` that is not its identifier. "
        f"On an aggregate, an entity or a projection, `id` is the identifier. "
        f"Mark `id` with `identifier=True`, or rename the field."
    )


def computed_id_message(owner: str) -> str:
    """Return the error text for class ``owner`` holding a ``@computed`` method named ``id``."""
    return (
        f"`{owner}` has a `@computed` method named `id`. On an aggregate, an "
        f"entity or a projection, `id` is the identifier, and a method cannot "
        f"compute it. Rename the method."
    )


def _inject_auto_id(new_dict: dict[str, Any], annots: dict[str, Any]) -> None:
    """Add a Pydantic-compatible auto-generated ``id`` field to the namespace."""
    annots["id"] = Annotated[str | int | UUID, BeforeValidator(_to_identity_form)]
    new_dict["id"] = PydanticField(
        default_factory=_generate_identity,
        validate_default=True,
        json_schema_extra={
            "identifier": True,
            "_auto_generated": True,
        },
    )


def _prepare_pydantic_namespace(
    new_dict: dict[str, Any],
    base_cls: type[OptionsMixin],
    opts: dict[str, Any],
    owner: str,
) -> None:
    """Prepare a class namespace for dynamic Pydantic class creation.

    ``_derive_element_class`` calls it when it moves a plain class onto a Pydantic
    base. Pydantic rejects an attribute that has no annotation and is not ignored.
    So the function annotates ``meta_`` as a ``ClassVar``. For an entity
    or aggregate base, it adds an auto-generated ``id`` field when the namespace
    declares no identifier and ``auto_add_id_field`` is not ``False``. For a
    projection base, it adds the field when the namespace declares no
    identifier and the projection is not abstract. ``owner`` is the class
    name the error text uses.

    Raises:
        IncorrectUsageError: On an entity, aggregate or projection base, the
            namespace declares a field named ``id`` that is not its identifier.
    """
    annots = new_dict.get("__annotations__", {}).copy()

    annots["meta_"] = ClassVar[Options]

    needs_identity = any(
        name == "auto_add_id_field" for name, _ in base_cls._default_options
    )
    is_projection = getattr(base_cls, "element_type", None) == DomainObjects.PROJECTION
    if needs_identity or is_projection:
        refuse_id_without_identifier_role(owner, new_dict, annots)

    if is_projection:
        # A projection takes no ``auto_add_id_field``, and an abstract one is
        # a base that needs no identifier.
        adds_id = not opts.get("abstract")
    else:
        adds_id = needs_identity and opts.get("auto_add_id_field", True) is not False

    if adds_id and not _namespace_declares_identifier(new_dict, annots):
        _inject_auto_id(new_dict, annots)

    new_dict["__annotations__"] = annots

    # The namespace already applied ``auto_add_id_field``, so this marker stops
    # BaseEntity.__init_subclass__ from injecting the id again.
    new_dict["__auto_id_handled__"] = True


def _track_id_field(cls: type) -> None:
    """Record the name of the identifier field of *cls* when it has exactly one.

    It mirrors the ``__track_id_field`` classmethods on ``BaseEntity`` and
    ``BaseProjection``. :func:`_derive_element_class` calls it to track identity
    again after ``meta_.abstract`` is cleared.
    """
    id_fields = [
        field
        for _, field in getattr(cls, _FIELDS, {}).items()
        if getattr(field, "identifier", False)
    ]
    if len(id_fields) == 1:
        setattr(cls, _ID_FIELD_NAME, id_fields[0].field_name)


# The string spellings of a boolean config flag. Config env-var interpolation
# yields only strings, so ``sanitize = "${SANITIZE|false}"`` with the variable
# unset arrives as the string ``"false"``. A plain ``bool(...)`` reads that string
# as True, the opposite of what the operator wrote. The config validator
# (protean.domain.config) parses against these sets. The field-level reader
# (protean.fields.spec) parses against them too, so both accept the same
# spellings.
TRUTHY_FLAG_SPELLINGS = frozenset({"true", "1", "yes", "on"})
FALSY_FLAG_SPELLINGS = frozenset({"false", "0", "no", "off", ""})


def _require_version_string(key: str, value: object, subject: str) -> str:
    """Return *value* if it is a string, else raise :class:`ConfigurationError`.

    *key* is ``"since"`` or ``"removal"`` and *subject* names what carries the
    version, for the error message.
    """
    if isinstance(value, str):
        return value
    message = (
        f"The `{key}` version of {subject} is {value!r}, which is not a string. "
        f'Write it as a string, such as "{key}": "0.20".'
    )
    # A number cannot be repaired: Python and JSON both read ``0.20`` as
    # ``0.2``, which sorts before ``0.18`` when versions are compared.
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        message += " A number loses its trailing zeros, so 0.20 arrives as 0.2."
    raise ConfigurationError(message)


def _normalize_deprecated(value: str | dict[str, Any] | None) -> dict[str, str] | None:
    """Normalize the ``deprecated`` value of an element decorator or a field.

    ``None`` stays ``None``. A version string such as ``"0.15"`` becomes
    ``{"since": "0.15"}``. A dict with ``since``, and optionally ``removal``,
    keeps those keys.

    Raises:
        ConfigurationError: If *value* is invalid, including a ``since`` or
            ``removal`` version that is not a string.
    """
    # `False` is also tolerated as a `None` synonym for backward compatibility,
    # but intentionally left off the type hint and docstring above.
    if value is None or value is False:  # type: ignore[comparison-overlap]
        return None
    if isinstance(value, str):
        return {"since": value}
    if isinstance(value, dict):
        if "since" not in value:
            raise ConfigurationError(
                f"The `deprecated` value must include a 'since' key (got {value!r})"
            )
        result = {
            "since": _require_version_string("since", value["since"], "`deprecated=`")
        }
        # ``removal: None`` means no removal version, as it does in ``ir diff``.
        if value.get("removal") is not None:
            result["removal"] = _require_version_string(
                "removal", value["removal"], "`deprecated=`"
            )
        return result
    raise ConfigurationError(
        f"Invalid `deprecated` value: {value!r}. "
        "Expected a version string or dict with 'since' (and optional 'removal') keys."
    )


def _check_element_options(
    base_cls: type[OptionsMixin], opts: dict[str, Any], element_name: str
) -> None:
    """Raise ``ConfigurationError`` for a moved, renamed, unknown or framework-set option."""
    moved_supplied = sorted(set(opts) & base_cls._moved_options.keys())
    if moved_supplied:
        moves = ", ".join(
            f"`{name}` is now set on "
            f"{base_cls._moved_options[name].format(name=element_name)}"
            for name in moved_supplied
        )
        raise ConfigurationError(f"Moved option(s): {moves}")

    renamed_supplied = sorted(set(opts) & base_cls._renamed_options.keys())
    if renamed_supplied:
        renames = ", ".join(
            f"`{old}` is now `{base_cls._renamed_options[old]}`"
            for old in renamed_supplied
        )
        raise ConfigurationError(f"Renamed option(s): {renames}")

    known_options = [name for (name, _) in base_cls._default_options]
    if not all(opt in known_options for opt in opts):
        raise ConfigurationError(f"Unknown option(s) {set(opts) - set(known_options)}")

    # Framework-internal options carry a default, so ``meta_`` always exposes them.
    # Only the framework sets them.
    internal_supplied = set(opts) & base_cls._internal_options
    if internal_supplied:
        names = ", ".join(f"`{name}`" for name in sorted(internal_supplied))
        raise ConfigurationError(
            f"Option(s) {names} are set by the framework and cannot be "
            f"provided directly."
        )


def _rebuild_on_base[T](
    element_cls: type[T], base_cls: type[OptionsMixin], opts: dict[str, Any]
) -> type[T]:
    """Return a copy of *element_cls* with *base_cls* as its only base.

    The copy carries a ``meta_`` built from *opts*.
    """
    try:
        original_cls = element_cls

        new_dict = element_cls.__dict__.copy()
        new_dict.pop("__dict__", None)  # Remove __dict__ to prevent recursion

        # Under PEP 649 and PEP 749 (Python 3.14+), a descriptor holds the
        # annotations, and ``__dict__`` lacks them. Helpers such as
        # ``_prepare_pydantic_namespace`` read them from new_dict.
        if "__annotations__" not in new_dict:
            new_dict["__annotations__"] = getattr(
                element_cls, "__annotations__", {}
            ).copy()

        new_dict["meta_"] = Options(opts)

        if issubclass(base_cls, BaseModel):
            _prepare_pydantic_namespace(new_dict, base_cls, opts, element_cls.__name__)

        element_cls = cast("type[T]", type(element_cls.__name__, (base_cls,), new_dict))

        _rebind_class_cells(element_cls, original_cls)
    except BaseException as exc:
        logger.debug("Error during Element registration: %s", repr(exc))
        raise
    return element_cls


def _set_meta_on_subclass(
    element_cls: type[Any], base_cls: type[OptionsMixin], opts: dict[str, Any]
) -> None:
    """Set ``meta_`` from *opts* on a class that already subclasses *base_cls*."""
    cast("type[OptionsMixin]", element_cls).meta_ = Options(opts)

    # The ClassVar annotation makes Pydantic ignore ``meta_`` during clone_class
    # and other dynamic class operations.
    if issubclass(base_cls, BaseModel):
        annots = inspect.get_annotations(element_cls)
        annots["meta_"] = ClassVar[Options]
        element_cls.__annotations__ = annots


def _finalize_element_meta(
    element_with_meta: type[OptionsMixin],
    normalized_deprecated: dict[str, str] | None,
) -> None:
    """Set default options, ``deprecated``, the message version and the identity field.

    *element_with_meta* must already have ``meta_``.

    Raises:
        ConfigurationError: If ``meta_.superseded_by`` is neither a class nor
            a string.
    """
    element_with_meta._set_defaults()

    # After _set_defaults, so the value does not interfere with element-specific
    # default logic.
    element_with_meta.meta_.deprecated = normalized_deprecated

    # The decorator and `register` paths both pass through here. So this check
    # rejects a bad event-only `superseded_by` value, such as an event instance or
    # a dict, before it reaches IR serialization or warning text.
    superseded_by = getattr(element_with_meta.meta_, "superseded_by", None)
    if superseded_by is not None and not isinstance(superseded_by, (str, type)):
        raise ConfigurationError(
            f"`superseded_by` must be an Event class or a name string, "
            f"got {superseded_by!r}"
        )

    # The decorator and `register` paths both pass through here, after ``meta_``
    # is set. So the message `version` option reaches ``__version__`` on every
    # path, including a class that subclasses ``BaseEvent`` or ``BaseCommand``.
    # Only message classes define the resolver.
    resolve_version = getattr(element_with_meta, "_resolve_declared_version", None)
    if resolve_version is not None:
        resolve_version()

    # A class that was abstract can be registered as concrete, as through
    # domain.register(). During class creation, __pydantic_init_subclass__
    # skipped __track_id_field(), because the inherited meta_.abstract was still
    # True then.
    if not element_with_meta.meta_.abstract and not hasattr(
        element_with_meta, _ID_FIELD_NAME
    ):
        _track_id_field(element_with_meta)


def _derive_element_class[T](
    element_cls: type[T],
    base_cls: type[OptionsMixin],
    **opts: Any,
) -> type[T]:
    # Extract and normalize the universal `deprecated` option before
    # checking against element-specific known options.
    raw_deprecated = opts.pop("deprecated", None)
    normalized_deprecated = _normalize_deprecated(raw_deprecated)

    _check_element_options(base_cls, opts, element_cls.__name__)

    if not issubclass(element_cls, base_cls):
        # The rebuilt class drops the user's bases, so scan them first.
        _reject_invariants(element_cls, getattr(base_cls, "element_type", ""))
        if issubclass(base_cls, BaseModel):
            # ``class_form`` imports this module, so this import breaks the cycle.
            from protean.utils.class_form import (  # noqa: PLC0415
                refuse_plain_class_model_validators,
                refuse_pydantic_computed_fields,
            )

            refuse_plain_class_model_validators(element_cls)
            refuse_pydantic_computed_fields(
                element_cls.__name__,
                [vars(held) for held in element_cls.__mro__],
                getattr(base_cls, "element_type", None),
            )
        element_cls = _rebuild_on_base(element_cls, base_cls, opts)
    else:
        _set_meta_on_subclass(element_cls, base_cls, opts)

    # `element_cls` is now guaranteed to be an ``OptionsMixin`` subclass
    # (either it already was, or it was rebuilt on top of ``base_cls``).
    _finalize_element_meta(
        cast("type[OptionsMixin]", element_cls), normalized_deprecated
    )

    return element_cls


# ``str.isdigit()`` accepts ``"²"``, and ``int()`` accepts ``" 5 "`` and ``"4_2"``.
_INTEGER_TEXT = re.compile(r"-?[0-9]+")


def _encodable(text: str) -> str:
    """Return *text* with each lone surrogate escaped, so an error message can hold it."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _to_integer_identity(value: Any) -> int:
    """Return *value* as the ``int`` that an ``integer`` identity holds.

    Raises:
        ValueError: *value* is neither an ``int`` nor ASCII digits with an
            optional leading minus. A ``bool`` is no ``int`` here.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        if not _INTEGER_TEXT.fullmatch(value):
            raise ValueError(f"'{_encodable(value)}' is not a valid integer")
        return int(value)
    raise ValueError(
        f"An `integer` identity must be an int or digit text, not "
        f"`{type(value).__name__}`"
    )


def _to_copied_identity_form(source_cls: type[Any], value: Any) -> Any:
    """Return *value* in the form a copy of the added ``id`` of *source_cls* holds.

    When the active domain registers *source_cls* and its ``identity_type`` is
    ``integer``, it returns digit text as an ``int``. In every other case it
    returns *value* unchanged. ``None`` always passes unchanged.

    Raises:
        ValueError: The integer rule applies, and *value* is neither an ``int``
            nor digit text.
    """
    if value is None or not current_domain:
        return value
    # A domain can read the fact events of another domain, whose identity type
    # can differ from its own.
    if current_domain.config[
        "identity_type"
    ] == IdentityType.INTEGER.value and current_domain.registry._holds(source_cls):
        return _to_integer_identity(value)
    return value


def _to_identity_form(value: Any) -> Any:
    """Return *value* in the form the active domain's ``identity_type`` holds.

    On a ``uuid`` domain it returns a ``UUID`` and turns UUID text into one. On a
    ``string`` domain it turns a ``UUID`` into its text. On an ``integer``
    domain it returns an ``int`` and turns digit text into one. With no active
    domain it returns *value* unchanged. ``None`` passes unchanged on every
    domain.

    Raises:
        ValueError: On a ``uuid`` domain, *value* is text that is no UUID, or is
            neither text nor a ``UUID``. On an ``integer`` domain, *value* is
            neither an ``int`` nor digit text.
    """
    if value is None or not current_domain:
        return value

    identity_type = current_domain.config["identity_type"]
    if identity_type == IdentityType.UUID.value:
        if isinstance(value, UUID):
            return value
        if isinstance(value, str):
            try:
                return UUID(value)
            except ValueError:
                raise ValueError(f"'{_encodable(value)}' is not a valid UUID") from None
        raise ValueError(
            f"A `uuid` identity must be a UUID or UUID text, not "
            f"`{type(value).__name__}`"
        )
    if identity_type == IdentityType.INTEGER.value:
        return _to_integer_identity(value)
    if identity_type == IdentityType.STRING.value and isinstance(value, UUID):
        return str(value)
    return value


def _generate_uuid_identity(identity_type: str | None) -> str | int | UUID:
    """Generate a UUID-based identity of the type that *identity_type* names.

    Without *identity_type*, the function uses the domain's configured type.
    """
    id_type = identity_type or current_domain.config["identity_type"]

    if id_type == IdentityType.INTEGER.value:
        return uuid4().int
    if id_type == IdentityType.STRING.value:
        return str(uuid4())
    if id_type == IdentityType.UUID.value:
        return uuid4()
    raise ConfigurationError(f"Unknown Identity Type '{id_type}'")


def _generate_function_identity(
    identity_function: Callable[[], Any] | None,
    identity_type: str | None,
) -> Any:
    """Call *identity_function*, falling back to the domain's identity function."""
    id_function = identity_function or current_domain._identity_function
    # This strategy ignores the identity type. The read stays so that, with no
    # active domain, a call that passes a function but no identity type raises
    # AttributeError.
    _ = identity_type or current_domain.config["identity_type"]

    if callable(id_function):
        return id_function()
    raise ConfigurationError("Identity function is invalid")


def _generate_identity(
    identity_strategy: str | None = None,
    identity_function: Callable[[], Any] | None = None,
    identity_type: str | None = None,
) -> str | int | UUID:
    """Generate a unique identity from the given or configured strategy and type.

    A given *identity_strategy* or *identity_type* overrides the domain's
    configuration.
    """
    id_value: str | int | UUID | None = None

    id_strategy = identity_strategy or current_domain.config["identity_strategy"]

    if id_strategy == IdentityStrategy.UUID.value:
        id_value = _generate_uuid_identity(identity_type)
    elif id_strategy == IdentityStrategy.FUNCTION.value:
        id_value = _generate_function_identity(identity_function, identity_type)
    else:
        raise ConfigurationError(f"Unknown Identity Strategy {id_strategy}")

    # An identity function can return None.
    if id_value is None:
        raise ConfigurationError("Failed to generate identity value")

    return id_value


def clone_class[ElementT: "Element"](
    cls: type[ElementT], new_name: str
) -> type[ElementT]:
    """Return a copy of ``cls`` with a new name.

    The copy has the same attributes, methods and metaclass as ``cls``.

    Args:
        cls: The class to clone.
        new_name: The name for the new class.

    Returns:
        The new class.

    Raises:
        TypeError: If ``cls`` is not a class or ``new_name`` is not a string.
        ValueError: If ``new_name`` is empty, is not a valid Python
            identifier, or is a reserved keyword.
    """
    _check_clone_arguments(cls, new_name)

    # For Pydantic models, creating a thin subclass is safer than
    # re-creating the class from __dict__.  Pydantic internalises field
    # defaults into model_fields during class creation, so a dict-copy
    # clone loses them.  A subclass inherits everything through the MRO.
    if issubclass(cls, BaseModel):
        pydantic_metaclass = cast(type, type(cls))
        new_cls = pydantic_metaclass(new_name, (cls,), {"__annotations__": {}})
        new_cls.__qualname__ = new_name
        return cast("type[ElementT]", new_cls)

    # Create the new class with the metaclass of ``cls``, so a custom
    # metaclass keeps its behavior on the copy.
    metaclass = cast(type, type(cls))
    new_cls = metaclass(new_name, cls.__bases__, _clonable_attrs(cls))

    new_cls.__qualname__ = new_name

    _rebind_class_cells(new_cls, cls)

    return cast("type[ElementT]", new_cls)


def _check_clone_arguments(cls: Any, new_name: Any) -> None:
    if not isinstance(cls, type):
        raise TypeError(f"Expected a class, got {type(cls).__name__}")

    if not isinstance(new_name, str):
        raise TypeError(f"Class name must be a string, got {type(new_name).__name__}")

    if not new_name:
        raise ValueError("Class name cannot be empty")

    if not new_name.isidentifier():
        raise ValueError(f"'{new_name}' is not a valid Python identifier")

    if keyword.iskeyword(new_name):
        raise ValueError(f"'{new_name}' is a reserved Python keyword")


def _slot_names(cls: type) -> set[str]:
    slots = getattr(cls, "__slots__", None)
    if isinstance(slots, (tuple, list)):
        return set(slots)
    if isinstance(slots, str):
        return {slots}
    return set()


def _clonable_attrs(cls: type) -> dict[str, Any]:
    excluded_attrs = {
        "__dict__",  # Instance attribute dictionary
        "__weakref__",  # Weak reference support
        "__module__",  # Will be set automatically by type()
        "__doc__",  # Will be inherited or can be set separately
        "__qualname__",  # clone_class sets it on the new class
    }
    # Skip slot descriptors to avoid conflicts when cloning classes with __slots__
    slot_names = _slot_names(cls)

    return {
        key: value
        for key, value in cls.__dict__.items()
        if key not in excluded_attrs and key not in slot_names
    }


__all__ = [
    "Clock",
    "DomainObjects",
    "IdentityStrategy",
    "IdentityType",
    "Processing",
    "SystemClock",
    "get_version",
]
