"""ResolvedField — post-resolution field metadata wrapper.

After FieldSpec resolution and Pydantic class creation, each field's
``FieldInfo`` is wrapped in a ``ResolvedField`` to provide Protean's
field reflection interface (required, identifier, max_length, as_dict, etc.).

This is the counterpart to ``FieldSpec`` (pre-resolution, user intent):

    FieldSpec  →  Pydantic FieldInfo  →  ResolvedField
    (what you write)   (what Pydantic uses)   (what Protean introspects)

Adapters, reflection utilities (``declared_fields``, ``fields``,
``attributes``), the ValueObject embedding field, and the persistence
layer all consume ``ResolvedField`` instances via the
``__container_fields__`` dict.
"""

import decimal
import types as _types
import typing
from datetime import date, datetime
from enum import Enum
from typing import Any

from annotated_types import Ge, Gt, Le, Lt, MaxLen, MinLen
from pydantic import Field as PydanticField
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import PydanticUndefined
from typing_extensions import TypeForm

from protean.exceptions import ValidationError
from protean.fields.base import (
    _FieldValidatorError,
    flatten_field_messages,
    merge_field_messages,
)

# ---------------------------------------------------------------------------
# Error message templates for ResolvedField.fail()
# ---------------------------------------------------------------------------
_ERROR_MESSAGES: dict[str, str] = {
    "unique": "{entity_name} with {field_name} '{value}' is already present.",
    "required": "is required",
}


class ResolvedField:
    """Wraps a Pydantic FieldInfo to provide Protean's field reflection API.

    Created during ``__pydantic_init_subclass__()`` for every domain element
    (Aggregate, Entity, ValueObject, Command, Event, Projection).  Stored in
    ``__container_fields__`` (accessed via the ``_FIELDS`` constant).

    Attributes extracted from ``FieldInfo``:
    - ``required``: True when field has no default/default_factory
    - ``default``: default value (None if undefined)
    - ``max_length``: from ``annotated_types.MaxLen`` in metadata
    - ``min_value`` / ``max_value``: from ``Ge``/``Gt``/``Le``/``Lt``
    - ``identifier``: from ``json_schema_extra``
    - ``unique``: from ``json_schema_extra`` (True if identifier)
    - ``referenced_as``: from ``json_schema_extra``
    """

    def __init__(
        self, field_name: str, field_info: Any, python_type: TypeForm[Any] | None
    ) -> None:
        self.field_name = field_name
        self.attribute_name = field_name
        self._python_type: TypeForm[Any] | None = python_type
        self._field_info = field_info

        # Extract description from FieldInfo
        self.description: str | None = (
            getattr(field_info, "description", None) if field_info is not None else None
        )

        # Extract metadata from json_schema_extra if present
        extra = _schema_extra(field_info)
        self.identifier = extra.get("identifier", False)
        self.referenced_as = extra.get("referenced_as")
        self.unique = extra.get("unique", False)
        self.increment = extra.get("increment", False)
        # FieldSpec-originated metadata
        self.sanitize = extra.get("sanitize", False)
        self.auto_now = extra.get("auto_now", False)
        self.auto_now_add = extra.get("auto_now_add", False)
        self.field_kind = extra.get("field_kind", "standard")
        self.precision: int | None = extra.get("precision")
        self.scale: int | None = extra.get("scale")
        self._validators = extra.get("_validators", [])
        self._error_messages = extra.get("_error_messages", {})
        self._auto_generated = extra.get("_auto_generated", False)
        self.transitions: dict[str, list[str]] | None = extra.get("transitions", None)
        # Old field name(s) this field was renamed from — carried on the
        # resolved field (unlike ``deprecated``) because deserialization
        # resolves aliases at runtime.
        self.renamed_from: list[str] | None = extra.get("_renamed_from")

        # Identifiers are always unique (matching legacy Field behavior)
        if self.identifier:
            self.unique = True

        if self.referenced_as:
            self.attribute_name = self.referenced_as

        # Extract required from FieldInfo
        self.required = field_info.is_required() if field_info is not None else False

        # Extract default from FieldInfo
        self.default = None
        if field_info is not None and field_info.default is not PydanticUndefined:
            self.default = field_info.default

        # Extract constraint metadata from FieldInfo.metadata
        self.max_length: int | None = None
        self.min_length: int | None = None
        self.min_value: Any = None
        self.max_value: Any = None
        if field_info is not None:
            _read_constraint_metadata(self, field_info.metadata)

    @property
    def pickled(self) -> bool:
        """Legacy compatibility — FieldSpec fields are never pickled."""
        return False

    @property
    def content_type(self) -> type | None:
        """For list[X] / dict[K, V] types, return the inner element/value type.

        This allows the SQLAlchemy adapter to determine the correct ARRAY
        element type (e.g., list[int] → int → ARRAY(Integer)), and lets a
        dict[str, VO] surface its value type for IR/schema emission.
        """
        python_type = self._python_type

        # Unwrap Optional/Union: list[str] | None → list[str]
        origin = typing.get_origin(python_type)
        if origin is _types.UnionType or origin is typing.Union:
            args = [a for a in typing.get_args(python_type) if a is not type(None)]
            if args:
                python_type = args[0]
                origin = typing.get_origin(python_type)

        type_args = typing.get_args(python_type)
        if origin is list:
            # The first element of a list[X] annotation is the element type X.
            return type_args[0] if type_args else None
        if origin is dict:
            # dict[K, V] → the VALUE type V (index 1), not the key.
            return type_args[1] if len(type_args) == 2 else None
        return None

    def as_dict(self, value: Any) -> Any:
        """Return JSON-compatible value of self."""
        if value is None:
            return None
        # Prefer custom to_dict() over Pydantic model_dump() — our VOs
        # serialize datetime/nested types to JSON-compatible strings.
        if hasattr(value, "to_dict"):
            return value.to_dict()
        if hasattr(value, "model_dump"):
            return value.model_dump()
        if isinstance(value, datetime):
            # ISO-8601 (T-separated), matching the message-metadata timestamp
            # path, rather than the space-separated ``str(value)``. The
            # naive/aware distinction and the UTC offset are preserved, so the
            # instant round-trips unchanged (a named zone is serialized as its
            # fixed offset, not the original tzinfo object).
            return value.isoformat()
        # ``datetime`` subclasses ``date``, so this must come *after* the
        # datetime check. Without it a plain ``date`` flows unserialized into
        # ``json.dumps`` (e.g. checksum computation) and raises.
        if isinstance(value, date):
            return value.isoformat()
        # Decimals are string-encoded so JSON/event payloads never round-trip
        # through a binary float and lose precision.
        if isinstance(value, decimal.Decimal):
            return str(value)
        if isinstance(value, Enum):
            return value.value
        # Handle lists/tuples of VOs or datetime values
        if isinstance(value, (list, tuple)):
            return [self.as_dict(item) for item in value]
        # Handle dict-of-VOs (dict[str, VO]) and other typed-value dicts,
        # serializing each value the same way (VOs via to_dict, etc.).
        if isinstance(value, dict):
            return {k: self.as_dict(v) for k, v in value.items()}
        return value

    def get_attribute_name(self) -> str:
        return self.referenced_as or self.field_name

    def fail(self, key: str, **kwargs: Any) -> None:
        """Raise a ValidationError with a formatted message.

        Matches the ``Field.fail()`` interface used by
        ``protean.infra.dao_write._validate_unique()``.
        """
        msg = _ERROR_MESSAGES.get(key, f"Validation failed: {key}")
        msg = msg.format(**kwargs)
        raise ValidationError({self.field_name: [msg]})


# ---------------------------------------------------------------------------
# FieldInfo metadata helpers
# ---------------------------------------------------------------------------
def _schema_extra(field_info: Any) -> dict[str, Any]:
    """Return the field's ``json_schema_extra`` dict, or an empty dict when
    there is no ``FieldInfo`` or its extra is not a dict."""
    if field_info is None:
        return {}
    extra = getattr(field_info, "json_schema_extra", None) or {}
    return extra if isinstance(extra, dict) else {}


def _read_constraint_metadata(field: "ResolvedField", metadata: list[Any]) -> None:
    """Copy the length and value bounds in ``FieldInfo.metadata`` onto ``field``."""
    for m in metadata:
        if isinstance(m, MaxLen):
            field.max_length = m.max_length
        elif isinstance(m, MinLen):
            field.min_length = m.min_length
        elif isinstance(m, Ge):
            field.min_value = m.ge
        elif isinstance(m, Gt):
            field.min_value = m.gt
        elif isinstance(m, Le):
            field.max_value = m.le
        elif isinstance(m, Lt):
            field.max_value = m.lt


# ---------------------------------------------------------------------------
# Pydantic error conversion helper
# ---------------------------------------------------------------------------
def convert_pydantic_errors(exc: PydanticValidationError) -> dict[str, list[str]]:
    """Convert Pydantic's ValidationError to Protean's {field: [messages]} format.

    A field validator's messages are keyed by the rule in
    ``flatten_field_messages``: a dict it raised becomes dotted keys under the
    field.
    """
    return pydantic_errors_and_codes(exc)[0]


def pydantic_errors_and_codes(
    exc: PydanticValidationError,
) -> tuple[dict[str, list[str]], list[str]]:
    """Return the ``convert_pydantic_errors`` messages and the codes field validators raised."""
    errors: dict[str, list[str]] = {}
    codes: list[str] = []
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else "_entity"
        cause = error.get("ctx", {}).get("error")
        if isinstance(cause, _FieldValidatorError):
            merge_field_messages(errors, flatten_field_messages(field, cause.messages))
            codes.extend(cause.codes)
            continue
        msg = error["msg"]
        # Normalise Pydantic's "Field required" to the Protean-canonical
        # "is required" so that downstream assertions stay consistent
        # with the legacy field system.
        if msg == "Field required":
            msg = "is required"
        # Strip Pydantic's "Value error, " prefix from custom validator messages
        elif msg.startswith("Value error, "):
            msg = msg[len("Value error, ") :]
        errors.setdefault(field, []).append(msg)
    return errors, codes


def validation_error_from_pydantic(exc: PydanticValidationError) -> ValidationError:
    """Return a Protean ``ValidationError`` with the messages and codes of ``exc``."""
    errors, codes = pydantic_errors_and_codes(exc)
    return ValidationError(errors, codes=codes)


# ---------------------------------------------------------------------------
# Custom-field redeclaration helper
# ---------------------------------------------------------------------------
def custom_field_declaration(field_info: Any) -> tuple[Any, Any]:
    """Return the ``(annotation, class attribute)`` pair that redeclares a custom field.

    Use it to rebuild a custom field (built by ``Custom``) on another element
    from the source field's ``FieldInfo``, as fact events and projected value
    objects do. The pair keeps the field's Pydantic metadata, its default or
    default factory, and its ``field_kind="custom"`` marker. Identity,
    uniqueness and Protean validators stay with the source field.
    """
    annotation = field_info.annotation
    if field_info.metadata:
        annotation = typing.Annotated[(annotation, *field_info.metadata)]

    # ``serialize_custom_value`` reads this kind to decide whether a value needs
    # ``as_dict`` before it reaches an adapter.
    kwargs: dict[str, Any] = {"json_schema_extra": {"field_kind": "custom"}}
    if field_info.default is not PydanticUndefined:
        kwargs["default"] = field_info.default
    elif field_info.default_factory is not None:
        kwargs["default_factory"] = field_info.default_factory

    return annotation, PydanticField(**kwargs)


# ---------------------------------------------------------------------------
# Custom-field serialization helper
# ---------------------------------------------------------------------------
def serialize_custom_value(field_obj: Any, value: Any) -> Any:
    """Return the stored form of a value held by a custom field.

    A custom field (built by ``Custom``) holds an instance of a type the store
    knows nothing about, so the persistence path and query filters both hand the
    adapter what ``as_dict`` returns instead. Any other field's value is returned
    untouched.

    ``field_obj`` may be a shadow attribute backing one field of an embedded
    value object; the real field hangs off it as ``field_obj.field_obj``, so the
    kind is read from there.
    """
    source = getattr(field_obj, "field_obj", field_obj)
    if getattr(source, "field_kind", None) == "custom":
        return source.as_dict(value)
    return value
