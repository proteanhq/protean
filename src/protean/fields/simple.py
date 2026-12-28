"""Factories for scalar fields, each returning a ``FieldSpec``."""

import datetime
import decimal
from collections.abc import Callable, Iterable, Mapping, Sequence
from enum import Enum as _Enum
from typing import TYPE_CHECKING, Any, Never

from protean.exceptions import IncorrectUsageError
from protean.fields.spec import _UNSET, ErrorMessages, FieldSpec, field


def String(  # pyright: ignore[reportRedeclaration]
    max_length: int = 255,
    min_length: int | None = None,
    sanitize: bool | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare a string field.

    Args:
        max_length: The most characters allowed.
        min_length: The fewest characters allowed.
        sanitize: ``True`` cleans HTML out of the value with ``bleach`` before
            storing it. Without ``bleach`` installed, the value stays raw.
            ``False`` stores the raw input. ``None`` follows the domain's
            ``[field_defaults] sanitize`` setting, which is off by default. The
            main defence is to encode the output where the value is rendered.
            Pass ``True`` only for a value rendered as HTML without output
            encoding.
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(
        str,
        max_length=max_length,
        min_length=min_length,
        sanitize=sanitize,
        **kwargs,
    )


def Text(  # pyright: ignore[reportRedeclaration]
    sanitize: bool | None = None, **kwargs: Any
) -> FieldSpec:
    """Declare a string field with no length limit.

    SQLAlchemy maps it to ``sa.Text``.

    Args:
        sanitize: As on [`String`][protean.fields.simple.String].
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(str, field_kind="text", sanitize=sanitize, **kwargs)


def Integer(  # pyright: ignore[reportRedeclaration]
    min_value: int | None = None,
    max_value: int | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare an integer field.

    Args:
        min_value: The lowest value allowed.
        max_value: The highest value allowed.
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(int, min_value=min_value, max_value=max_value, **kwargs)


def Float(  # pyright: ignore[reportRedeclaration]
    min_value: float | None = None,
    max_value: float | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare a floating-point field.

    Args:
        min_value: The lowest value allowed.
        max_value: The highest value allowed.
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(float, min_value=min_value, max_value=max_value, **kwargs)


def Decimal(  # pyright: ignore[reportRedeclaration]
    min_value: decimal.Decimal | float | None = None,
    max_value: decimal.Decimal | float | None = None,
    precision: int | None = None,
    scale: int | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare an exact decimal field that holds a ``decimal.Decimal``.

    Use it for money and other values where binary floating-point rounding is not
    acceptable. JSON and event payloads carry the value as a string, so it never
    passes through a float.

    Pydantic checks ``precision`` and ``scale`` as ``max_digits`` and
    ``decimal_places``. PostgreSQL, MySQL, MariaDB and SQL Server also map them to
    ``NUMERIC(precision, scale)``. SQLite stores the exact value as text. A
    declaration sets both or neither. MySQL, MariaDB and SQL Server refuse a field
    with a column of its own that sets neither, unless a custom database model
    declares the column's type.

    Args:
        min_value: The lowest value allowed.
        max_value: The highest value allowed.
        precision: The total number of digits. It needs a ``scale``.
        scale: The number of digits after the decimal point. It needs a
            ``precision``.
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(
        decimal.Decimal,
        min_value=min_value,
        max_value=max_value,
        precision=precision,
        scale=scale,
        **kwargs,
    )


def Boolean(**kwargs: Any) -> FieldSpec:  # pyright: ignore[reportRedeclaration]
    """Declare a boolean field.

    Args:
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(bool, **kwargs)


def Date(**kwargs: Any) -> FieldSpec:  # pyright: ignore[reportRedeclaration]
    """Declare a ``datetime.date`` field.

    It takes the ``auto_now`` and ``auto_now_add`` options, as on
    [`DateTime`][protean.fields.simple.DateTime].

    Args:
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(datetime.date, **kwargs)


def DateTime(**kwargs: Any) -> FieldSpec:  # pyright: ignore[reportRedeclaration]
    """Declare a ``datetime.datetime`` field.

    Pass ``auto_now=True`` to set the current UTC time on every save. Pass
    ``auto_now_add=True`` to set it only on create. Both work as in Django, and a
    field takes at most one of the two.

    Args:
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    return FieldSpec(datetime.datetime, **kwargs)


def Identifier(  # pyright: ignore[reportRedeclaration]
    identifier: bool = False, **kwargs: Any
) -> FieldSpec:
    """Declare a UUID-like string field.

    Args:
        identifier: Whether the field is the entity's identity. An identity field
            with no default gets a generated UUID.
        **kwargs: Field options, as listed on ``FieldSpec``.
    """
    kwargs["identifier"] = identifier
    return FieldSpec(str, field_kind="identifier", **kwargs)


def Auto(  # pyright: ignore[reportRedeclaration]
    *,
    increment: Never = _UNSET,  # type: ignore[assignment]
    identifier: bool = False,
    identity_strategy: str | None = None,
    identity_function: str | Callable[..., Any] | None = None,
    identity_type: str | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare a string field whose value the domain's identity settings generate.

    The field is never required.

    Args:
        increment: Removed. Any value raises ``IncorrectUsageError``.
        identifier: Whether the field is the entity's identity.
        identity_strategy: ``"uuid"`` or ``"function"``, in place of the domain's
            ``identity_strategy`` setting.
        identity_function: The function that generates the identity under the
            ``"function"`` strategy.
        identity_type: ``"string"``, ``"integer"`` or ``"uuid"``, in place of the
            domain's ``identity_type`` setting.
        **kwargs: Field options, as listed on ``FieldSpec``.

    Raises:
        IncorrectUsageError: ``increment`` is passed.
    """
    if increment is not _UNSET:
        raise IncorrectUsageError(
            "`Auto()` does not accept `increment`, because no database assigns "
            "a field's value. Declare a sequence number as "
            "`field(default_factory=..., unique=True)`, with a function that "
            "returns the next number. Leave `unique=True` out on an "
            "event-sourced aggregate, its entities and a value object, which "
            "refuse it."
        )
    kwargs["required"] = False
    kwargs["identifier"] = identifier
    spec = FieldSpec(str, field_kind="auto", **kwargs)
    spec._identity_strategy = identity_strategy
    spec._identity_function = identity_function
    spec._identity_type = identity_type
    return spec


def auto(**kwargs: Any) -> Any:  # pyright: ignore[reportRedeclaration]
    """Declare a field whose value comes from the domain's identity settings.

    The annotation states the field's type. ``auto`` accepts the options of
    [`field`][protean.fields.spec.field], apart from ``default`` and
    ``default_factory``.
    """
    if "default" in kwargs or "default_factory" in kwargs:
        raise TypeError(
            "auto() generates its value and takes neither `default` nor "
            "`default_factory`. Use `field(default_factory=...)` for a custom "
            "default."
        )
    declaration = field(**kwargs)
    declaration._auto = True
    return declaration


def Status(  # pyright: ignore[reportRedeclaration]
    enum_cls: type,
    *,
    transitions: dict[Any, Any] | None = None,
    **kwargs: Any,
) -> FieldSpec:
    """Declare a field that holds an Enum's value, with optional transition rules.

    Valid values are the ``value`` attributes of the Enum's members. A ``default``
    may be an Enum member or its value.

    Args:
        enum_cls: The Enum class whose member values the field accepts.
        transitions: A map from each state to the states it may change to.
            When it is given, the field rejects any change not in the map. A state that is
            not a key in the map is terminal: no change away from it is allowed. An
            empty map makes every state terminal. Each state is a member of
            ``enum_cls`` or a member value. The class that declares the field
            raises ``IncorrectUsageError`` on any other state, and on a map
            that is not a mapping from each state to a list of states.
        **kwargs: Field options, as listed on ``FieldSpec``.

    Raises:
        IncorrectUsageError: ``enum_cls`` is not an Enum class.

    Example::

        class OrderStatus(Enum):
            DRAFT = "DRAFT"
            PLACED = "PLACED"
            CONFIRMED = "CONFIRMED"

        status = Status(OrderStatus, transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        })
    """
    if not (isinstance(enum_cls, type) and issubclass(enum_cls, _Enum)):
        raise IncorrectUsageError(
            "Status() requires an Enum class as the first argument"
        )

    if "default" in kwargs and isinstance(kwargs["default"], _Enum):
        kwargs["default"] = kwargs["default"].value

    return FieldSpec(
        str,
        field_kind="status",
        choices=enum_cls,
        transitions=transitions,
        **kwargs,
    )


def Custom(  # pyright: ignore[reportRedeclaration]
    python_type: type,
    *,
    validators: Iterable[Any] = (),
    serializers: Iterable[Any] = (),
    **constraints: Any,
) -> FieldSpec:
    """Declare a field over a custom Python type.

    Use it for a type with no built-in factory. It gives the field constraints,
    ``required``, a default or an adapter mapping.

    Args:
        python_type: The field's Python type (any class).
        validators: The Pydantic validators that parse a raw value into an
            instance. Pydantic cannot parse a class that has no schema of its
            own. Such a class needs at least a ``PlainValidator`` that builds the
            instance. Without one, the class that declares the field fails at
            creation. An ``AfterValidator`` runs after that cast and receives the
            parsed instance.
        serializers: The Pydantic serializers, such as ``PlainSerializer``, that
            turn an instance into a plain value for ``model_dump``. Persistence and
            event payloads use the value's ``to_dict()`` when it has one. Implement
            ``to_dict()`` on the type so the value round-trips through save, reload
            and event replay.
        **constraints: Field options, as listed on ``FieldSpec``, except
            ``choices``.

    Raises:
        IncorrectUsageError: ``choices`` is passed.

    Example::

        from pydantic import PlainValidator, PlainSerializer

        brand: Custom(
            Color,
            validators=[PlainValidator(parse_color)],
            serializers=[PlainSerializer(lambda c: c.hex, return_type=str)],
            required=True,
        )

    A custom type that defines ``__get_pydantic_core_schema__`` needs no
    ``validators``. Declare it as ``Custom(CustomType)``, and give it ``to_dict()``
    for persistence as above.
    """
    if constraints.get("choices") is not None:
        raise IncorrectUsageError(
            "Custom() does not support choices: a choice set replaces the field's "
            "type with a Literal of the choice values, which discards the custom "
            "type and skips the parser. Use String(choices=...) or Status() for a "
            "closed vocabulary of primitive values."
        )

    # FieldSpec reads type-specific constraints such as ``max_length`` off
    # ``python_type``. An ``Annotated`` wrapper there would hide the base type and
    # drop the constraint, so the metadata stays off ``python_type``.
    # ``resolve_type`` attaches the metadata when it builds the annotation.
    spec = FieldSpec(python_type, field_kind="custom", **constraints)
    spec._custom_metadata = (*validators, *serializers)
    return spec


# Type checkers see each factory return the field's Python type, as the mypy plugin
# does. Pylance's ``dataclass_transform`` then builds the right ``__init__``
# parameters for domain elements.
if TYPE_CHECKING:

    def String(  # type: ignore[misc]
        max_length: int = 255,
        min_length: int | None = None,
        sanitize: bool | None = None,
        **kwargs: Any,
    ) -> str:
        """Declare a string field."""
        ...

    def Text(sanitize: bool | None = None, **kwargs: Any) -> str:  # type: ignore[misc]
        """Declare a string field with no length limit."""
        ...

    def Integer(  # type: ignore[misc]
        min_value: int | None = None,
        max_value: int | None = None,
        **kwargs: Any,
    ) -> int:
        """Declare an integer field."""
        ...

    def Float(  # type: ignore[misc]
        min_value: float | None = None,
        max_value: float | None = None,
        **kwargs: Any,
    ) -> float:
        """Declare a floating-point field."""
        ...

    def Decimal(  # type: ignore[misc]
        min_value: decimal.Decimal | float | None = None,
        max_value: decimal.Decimal | float | None = None,
        precision: int | None = None,
        scale: int | None = None,
        **kwargs: Any,
    ) -> decimal.Decimal:
        """Declare an exact decimal field that holds a ``decimal.Decimal``."""
        ...

    def Boolean(**kwargs: Any) -> bool:  # type: ignore[misc]
        """Declare a boolean field."""
        ...

    def Date(**kwargs: Any) -> datetime.date:  # type: ignore[misc]
        """Declare a ``datetime.date`` field."""
        ...

    def DateTime(**kwargs: Any) -> datetime.datetime:  # type: ignore[misc]
        """Declare a ``datetime.datetime`` field."""
        ...

    def Identifier(identifier: bool = False, **kwargs: Any) -> str:  # type: ignore[misc]
        """Declare a UUID-like string field."""
        ...

    def Auto(  # type: ignore[misc]
        *,
        increment: Never = ...,
        identifier: bool = False,
        identity_strategy: str | None = None,
        identity_function: str | Callable[..., Any] | None = None,
        identity_type: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Declare a string field whose value the domain's identity settings generate."""
        ...

    def auto(  # type: ignore[misc]
        *,
        max_length: int | None = None,
        min_length: int | None = None,
        min_value: float | decimal.Decimal | None = None,
        max_value: float | decimal.Decimal | None = None,
        greater_than: float | decimal.Decimal | None = None,
        less_than: float | decimal.Decimal | None = None,
        precision: int | None = None,
        scale: int | None = None,
        pattern: str | None = None,
        choices: list[Any] | None = None,
        unique: bool = False,
        identifier: bool = False,
        sanitize: bool | None = None,
        validators: Iterable[Callable[..., Any]] = (),
        description: str = "",
        deprecated: str | dict[str, Any] | None = None,
        renamed_from: str | list[str] | tuple[str, ...] | None = None,
        init: bool = True,
        frozen: bool = False,
        error_messages: ErrorMessages | None = None,
        transitions: Mapping[Any, Sequence[Any]] | None = None,
    ) -> Any:
        """Declare a field whose value comes from the domain's identity settings."""
        ...

    def Status(  # type: ignore[misc]
        enum_cls: type,
        *,
        transitions: dict[Any, Any] | None = None,
        **kwargs: Any,
    ) -> str:
        """Declare a field that holds an Enum's value, with optional transition rules."""
        ...

    def Custom[T](  # type: ignore[misc]
        python_type: type[T],
        *,
        validators: Iterable[Any] = (),
        serializers: Iterable[Any] = (),
        **constraints: Any,
    ) -> T:
        """Declare a field over a custom Python type."""
        ...
