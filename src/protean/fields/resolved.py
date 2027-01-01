"""Field metadata read after Pydantic builds a class, and Pydantic error helpers."""

import base64
import decimal
import types as _types
import typing
import uuid
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import Any

from annotated_types import Ge, Gt, Le, Lt, MaxLen, MinLen
from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import PydanticUndefined
from typing_extensions import TypeForm

from protean.exceptions import ValidationError
from protean.fields import ir_mapping
from protean.fields.base import (
    _FieldValidatorError,
    flatten_field_messages,
    merge_field_messages,
)
from protean.fields.canonical_json import canonical_json
from protean.fields.conversion import (
    find_conversion,
    find_item_conversion,
    stored_annotation,
)
from protean.fields.mixins import REMOVED_REFERENCED_AS, refuse_referenced_as
from protean.utils import (
    IdentityStrategy,
    IdentityType,
    _to_identity_form,
    _to_integer_identity,
)
from protean.utils.class_form import FRAMEWORK_BUILT, HELD_BY
from protean.utils.globals import current_domain
from protean.utils.reflection import _FIELDS, id_field

# The text form of a UUID, ``8-4-4-4-12`` hexadecimal digits, has 36 characters.
GENERATED_UUID_TEXT_LENGTH = 36

_ERROR_MESSAGES: dict[str, str] = {
    "unique": "{entity_name} with {field_name} '{value}' is already present.",
    "required": "is required",
}


class ResolvedField:
    """Expose Protean's field reflection API over a Pydantic ``FieldInfo``.

    ``__pydantic_init_subclass__()`` builds one for each field of every domain
    element and stores it in ``__container_fields__``. Adapters, the reflection
    helpers and the persistence layer read fields through it. A ``FieldSpec``
    records what the author declared. A ``ResolvedField`` describes the field
    Pydantic built from it.

    Args:
        field_name: The field's name on the element.
        field_info: The Pydantic ``FieldInfo``. ``None`` gives an optional field
            with no constraints.
        python_type: The field's type annotation.
    """

    # Whether a ``@computed`` method gives the field its value.
    computed: bool = False
    referenced_as = REMOVED_REFERENCED_AS

    def __init__(
        self, field_name: str, field_info: Any, python_type: TypeForm[Any] | None
    ) -> None:
        self.field_name = field_name
        self._bind(field_info, python_type)

    def _bind(self, field_info: Any, python_type: TypeForm[Any] | None) -> None:
        """Read the field's options and type from ``field_info`` and ``python_type``.

        A value object calls it again when Pydantic rebuilds the model and the
        field's forward reference resolves to a class.
        """
        self.attribute_name = self.field_name
        self._python_type: TypeForm[Any] | None = python_type
        self._field_info = field_info
        # The converter and serializer of the field, and those of each item of
        # a list or a set or of each dict value.
        self._conversion = find_conversion(
            python_type, field_info.metadata if field_info is not None else ()
        )
        self._item_conversion = find_item_conversion(python_type)

        self.description: str | None = (
            getattr(field_info, "description", None) if field_info is not None else None
        )

        extra = _schema_extra(field_info)
        refuse_referenced_as(extra)
        self.identifier = extra.get("identifier", False)
        self.unique = extra.get("unique", False)
        self.sanitize = extra.get("sanitize", False)
        self.auto_now = extra.get("auto_now", False)
        self.auto_now_add = extra.get("auto_now_add", False)
        self.field_kind = extra.get("field_kind", "standard")
        self.precision: int | None = extra.get("precision")
        self.scale: int | None = extra.get("scale")
        # A whole-value regular expression, from ``field(pattern=...)``.
        self.pattern: str | None = extra.get("_pattern")
        self._validators = extra.get("_validators", [])
        self._error_messages = extra.get("_error_messages", {})
        self._auto_generated = extra.get("_auto_generated", False)
        # A copy of the added ``id`` on a fact event or a projected value object.
        self._added_id_copy: bool = extra.get("_added_id_copy", False)
        self._annotated_auto = extra.get("_annotated_auto", False)
        self._from_annotation: bool = extra.get("_from_annotation", False)
        # The ``identity_type`` an ``Auto`` field sets in place of the domain's.
        self._identity_type: str | None = extra.get("_identity_type")
        # The ``identity_strategy`` an ``Auto`` field sets in place of the domain's.
        self._identity_strategy: str | None = extra.get("_identity_strategy")
        # An identifier with no default of its own, whose value Protean generates.
        self._generated_identity: bool = extra.get("_generated_identity", False)
        self.transitions: dict[Any, list[Any]] | None = extra.get("transitions", None)
        self.frozen: bool = extra.get("_frozen", False)
        # Unlike ``deprecated``, ``renamed_from`` stays on the resolved field,
        # because deserialization resolves old names at runtime.
        self.renamed_from: list[str] | None = extra.get("_renamed_from")
        # A framework table stores a value object field in one column, so its
        # layout does not change with the value object's fields.
        # The entity base sets it from ``STORED_WHOLE`` on the class.
        self._stored_whole = False

        # Whether the author wrote ``unique=True``, which an identifier implies.
        self._declared_unique: bool = self.unique
        # An identifier is unique, as in ``Field``.
        if self.identifier:
            self.unique = True

        self.required = field_info.is_required() if field_info is not None else False
        self.default = None
        if field_info is not None and field_info.default is not PydanticUndefined:
            self.default = field_info.default
        self.max_length: int | None = None
        self.min_length: int | None = None
        self.min_value: Any = None
        self.max_value: Any = None
        self.greater_than: Any = None
        self.less_than: Any = None
        if field_info is not None:
            _read_constraint_metadata(self, field_info.metadata)
            if self._conversion is not None:
                for name, bound in self._conversion.bounds.items():
                    setattr(self, name, bound)
            _check_bounds(self, field_info.metadata)

    @property
    def pickled(self) -> bool:
        """Return ``False``: a ``FieldSpec`` field is never pickled.

        ``ValueObjectList`` has the same attribute.
        """
        return False

    @property
    def content_type(self) -> type | None:
        """Return the item type of a list or a set, or the value type of a dict.

        It returns ``None`` for any other type. It removes an Optional wrapper
        first. The IR and schema output read the value type of a dict of value
        objects from it.
        """
        item: type | None = _item_type(self._python_type)
        return item

    @property
    def _stored_type(self) -> TypeForm[Any] | None:
        """Return the type a data store holds the field in.

        It is the field's annotation, with a class that has a serializer
        replaced by the type the serializer returns.
        """
        stored: TypeForm[Any] | None = stored_annotation(
            self._python_type, self._conversion
        )
        return stored

    @property
    def _stored_content_type(self) -> type | None:
        """Return ``content_type`` as a data store holds it, read from ``_stored_type``.

        The SQLAlchemy adapter picks the ``ARRAY`` item type from it, such as
        ``ARRAY(Integer)`` for ``list[int]`` or ``set[int]``.
        """
        item: type | None = _item_type(self._stored_type)
        return item

    @property
    def has_converter(self) -> bool:
        """Whether the field, or each item of it, declares a converter."""
        return self._conversion is not None or self._item_conversion is not None

    def _serialized(self, value: Any) -> Any:
        """Return ``value`` with each instance of a class that has a serializer replaced by its output.

        Any other item or value stays as it is. On a field that has a serializer,
        a tuple, a set or a frozenset comes back as a list.
        """
        conversion = self._conversion or self._item_conversion
        if conversion is None:
            return value
        dump = conversion.dump
        # The class can subclass ``list`` or ``dict``, so it is checked first.
        if isinstance(value, conversion.python_type):
            return dump(value)
        if isinstance(value, (list, tuple)):
            return [dump(item) for item in value]
        if isinstance(value, (set, frozenset)):
            # A list, because a serializer can return a dict, which has no hash.
            return [dump(item) for item in value]
        if isinstance(value, dict):
            return {key: dump(item) for key, item in value.items()}
        return value

    def default_as_dict(self, default: Any) -> Any:
        """Return a declared default in the JSON form ``as_dict`` gives for a new instance's value.

        A default that the field's type refuses keeps its declared value. So
        does the default of a field that has no converter.
        """
        return self.as_dict(self._converted(default))

    def _converted(self, default: Any) -> Any:
        if self._conversion is None and self._item_conversion is None:
            return default
        annotation: Any = self._python_type
        if self._field_info.metadata:
            annotation = typing.Annotated[(annotation, *self._field_info.metadata)]
        try:
            return TypeAdapter(annotation).validate_python(default)
        except Exception:  # noqa: BLE001 - a converter can raise any error
            # A validator of the class can turn such a default into a value the
            # converter takes.
            return default

    def as_dict(self, value: Any) -> Any:
        """Return ``value`` in its JSON form, as ``json_form`` gives it.

        A class that has a serializer takes the JSON form of its output.
        """
        serialized = self._serialized(value)
        if self._item_conversion is not None and isinstance(value, (set, frozenset)):
            # The serializer can return equal values for different instances.
            items = _distinct([json_form(item) for item in serialized])
            return sorted(items, key=canonical_json)
        return json_form(serialized)

    def get_attribute_name(self) -> str:
        """Return the name the field takes in the data store."""
        return self.field_name

    def fail(self, key: str, **kwargs: Any) -> None:
        """Raise ``ValidationError`` with the ``key`` message, formatted by ``kwargs``.

        It takes the arguments of ``Field.fail()``, so
        ``protean.infra.dao_write._validate_unique()`` calls either one. The
        field's own ``error_messages`` text under ``key`` replaces the default
        message. It takes no placeholder.
        """
        custom = self._error_messages.get(key)
        if custom is not None:
            msg = custom.format()
        else:
            msg = _ERROR_MESSAGES.get(key, f"Validation failed: {key}")
            msg = msg.format(**kwargs)
        raise ValidationError({self.field_name: [msg]})


def json_form(value: Any) -> Any:
    """Return ``value`` in its JSON form.

    Each type has one form at every position: a field value, a list or set
    item, a dict value and a value object's field. A set writes as a list
    ordered by each item's RFC 8785 canonical JSON text.
    """
    if value is None:
        return None
    # A value object's ``to_dict()`` turns datetimes and nested values into
    # JSON-compatible strings. This check therefore runs before ``model_dump()``.
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, (list, tuple)):
        return [json_form(item) for item in value]
    if isinstance(value, (set, frozenset)):
        # The key is the text of the item's JSON form, so an Enum sorts by
        # its value and a value object by its ``to_dict()`` object. The order
        # stays the same across processes, whatever the hash seed.
        return sorted((json_form(item) for item in value), key=canonical_json)
    if isinstance(value, dict):
        return {k: json_form(v) for k, v in value.items()}
    return _scalar_json_form(value)


def _scalar_json_form(value: Any) -> Any:
    """Return the JSON form of a value that is no container and no element."""
    if isinstance(value, datetime):
        # The message metadata timestamps also use ISO 8601 with a ``T``
        # separator. The format keeps the naive or aware state and the UTC
        # offset. The instant round-trips unchanged. A named zone becomes its
        # fixed offset.
        return value.isoformat()
    # ``datetime`` subclasses ``date``, so this check follows the datetime
    # check. An unconverted ``date`` makes ``json.dumps`` raise, as in checksum
    # computation.
    if isinstance(value, date):
        return value.isoformat()
    # The text keeps microseconds and the UTC offset when the value has them.
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return _iso_duration(value)
    # Standard base64 with padding, as RFC 4648 section 4 defines it.
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    # A string keeps a ``Decimal`` exact in JSON and event payloads, which a
    # binary float would round.
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    # ``str()`` gives the lowercase hyphenated RFC 4122 text.
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _iso_duration(value: timedelta) -> str:
    """Return ``value`` as an ISO 8601 duration in days, hours, minutes and seconds.

    The form is ``[-]P[<d>D][T[<h>H][<m>M][<s>[.<f>]S]]``. A negative duration
    writes a minus sign and then the parts of its absolute value. Zero parts are
    left out, and a zero duration writes ``PT0S``. Years, months and weeks are
    never written, because a month and a year have no fixed length.
    """
    sign = "-" if value < timedelta(0) else ""
    value = abs(value)
    hours, rest = divmod(value.seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    time_part = ""
    if hours:
        time_part += f"{hours}H"
    if minutes:
        time_part += f"{minutes}M"
    if seconds or value.microseconds:
        fraction = (
            f".{value.microseconds:06d}".rstrip("0") if value.microseconds else ""
        )
        time_part += f"{seconds}{fraction}S"
    day_part = f"{value.days}D" if value.days else ""
    if not day_part and not time_part:
        return "PT0S"
    return f"{sign}P{day_part}{'T' + time_part if time_part else ''}"


def _item_type(python_type: Any) -> Any:
    """Return the item type of a list or a set, or the value type of a dict, else ``None``."""
    python_type = _without_optional(python_type)
    origin = typing.get_origin(python_type)
    type_args = typing.get_args(python_type)
    if len(type_args) != (2 if origin is dict else 1) or origin not in (
        list,
        set,
        dict,
    ):
        return None
    item = type_args[-1]
    # A length bound on each item, as in ``list[str]``, and a shared item
    # type's options leave the item type.
    if typing.get_origin(item) is typing.Annotated:
        item = typing.get_args(item)[0]
    return item


def _without_optional(python_type: Any) -> Any:
    """Return the first non-``None`` member of a union, or ``python_type`` itself."""
    origin = typing.get_origin(python_type)
    if origin is _types.UnionType or origin is typing.Union:
        # A union always has a non-``None`` member: ``None | None`` is ``None``.
        return next(a for a in typing.get_args(python_type) if a is not type(None))
    return python_type


def _sole_member(python_type: Any) -> Any:
    """Return the one non-``None`` member of ``X | None``, or ``python_type`` itself."""
    origin = typing.get_origin(python_type)
    if origin is _types.UnionType or origin is typing.Union:
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        if len(args) == 1:
            return args[0]
    return python_type


def _is_free_form_item(item_type: Any) -> bool:
    item_type = _sole_member(item_type)
    if item_type is Any or item_type is object:
        return True
    return typing.get_origin(item_type) is dict and typing.get_args(item_type) == (
        str,
        Any,
    )


def holds_json_items(field: Any) -> bool:
    """Return ``True`` when ``field`` is a list or a set whose serializer returns a dict or a list for each item."""
    if not is_list_or_set_field(field):
        return False
    item = field._item_conversion
    return item is not None and typing.get_origin(item.stored_type) is not None


def is_free_form_list(field: Any) -> bool:
    """Return ``True`` when ``field`` is a list that declares no item type.

    A free-form list is ``list``, ``list[Any]``, ``list[object]`` or
    ``list[dict[str, Any]]``, with or without ``| None`` on the list or on its
    item. ``List()`` declares ``list[Any]``. A union of a list with another type,
    such as ``list[Any] | dict[str, Any]``, is not a list. A field that is not a
    ``ResolvedField``, such as a value object or an association, returns ``False``.
    """
    if not isinstance(field, ResolvedField):
        return False
    return is_free_form_list_type(_sole_member(field._stored_type))


def is_list_or_set_field(field: Any) -> bool:
    """Return ``True`` when ``field`` is a list or a set, typed or free-form.

    ``list[str]``, ``set[str]`` and ``list[str] | None`` qualify. A union with
    another type, such as ``list[str] | dict[str, Any]``, does not. A field that
    is not a ``ResolvedField`` returns ``False``.
    """
    if not isinstance(field, ResolvedField):
        return False
    python_type = _sole_member(field._stored_type)
    if python_type in (list, set, frozenset):
        return True
    return typing.get_origin(python_type) in (list, set, frozenset)


def stored_type_members(field: ResolvedField) -> list[Any]:
    """Return each member of the type a data store holds ``field`` in, without type arguments.

    ``dict[str, int] | None`` gives ``dict`` and ``NoneType``. A type that is
    not a union gives one member. A ``type`` statement gives the members of its
    value, and ``Annotated[X, ...]`` gives those of ``X``. A ``type`` statement
    whose value does not evaluate gives itself.
    """
    return _type_members(field._stored_type, ())


def _type_members(python_type: Any, seen: tuple[Any, ...]) -> list[Any]:
    """Return the members of ``python_type``, as ``stored_type_members`` gives them.

    ``seen`` holds the ``type`` statements already expanded, so one that names
    itself stops.
    """
    origin = typing.get_origin(python_type)
    if origin is typing.Annotated:
        return _type_members(typing.get_args(python_type)[0], seen)
    if origin in (_types.UnionType, typing.Union):
        return [
            each
            for member in typing.get_args(python_type)
            for each in _type_members(member, seen)
        ]
    if not isinstance(origin or python_type, typing.TypeAliasType):
        return [origin or python_type]
    if python_type in seen:
        return []
    try:
        value = _alias_value(python_type)
    except Exception:  # noqa: BLE001 - evaluating the value can raise any error
        return [python_type]
    return _type_members(value, (*seen, python_type))


def _alias_value(alias: Any) -> Any:
    """Return the value of a ``type`` statement, with the arguments of ``Alias[...]`` in place of its parameters."""
    generic = typing.get_origin(alias)
    if generic is None:
        return alias.__value__
    value = generic.__value__
    given = dict(zip(generic.__type_params__, typing.get_args(alias), strict=False))
    if isinstance(value, typing.TypeVar):
        return given.get(value, value)
    parameters = getattr(value, "__parameters__", ())
    if not parameters:
        return value
    return value[tuple(given.get(each, each) for each in parameters)]


def accepts_none(field: ResolvedField) -> bool:
    """Return ``True`` when ``field``'s annotation, or the type a data store holds it in, includes ``None``.

    ``str | None`` with no default is required and still accepts ``None``.
    """
    python_type: Any = field._python_type
    return type(None) in (*typing.get_args(python_type), *stored_type_members(field))


def is_converted_instance(field: ResolvedField, value: Any) -> bool:
    """Return ``True`` when ``value`` is an instance of the class that the serializer of ``field`` or of its items takes."""
    conversion = field._conversion or field._item_conversion
    return conversion is not None and isinstance(value, conversion.python_type)


def is_whole_collection(field: ResolvedField, value: Any) -> bool:
    """Return ``True`` when ``value`` stands for the whole value of the list or set ``field``.

    A list, a tuple, a set or a frozenset does, and so does an instance of the
    class of a field whose own serializer returns a list. An instance of the
    item's class is one item, even when the class subclasses ``tuple``.
    """
    if is_converted_instance(field, value):
        return field._conversion is not None
    return isinstance(value, (list, tuple, set, frozenset))


def _is_set_field(field: ResolvedField) -> bool:
    python_type = _sole_member(field._python_type)
    return (typing.get_origin(python_type) or python_type) in (set, frozenset)


def holds_one_str(field: Any) -> bool:
    """Return ``True`` when ``field`` holds one ``str``, optional or not."""
    if not isinstance(field, ResolvedField):
        return False
    python_type = _sole_member(field._stored_type)
    if typing.get_origin(python_type) is typing.Annotated:
        python_type = typing.get_args(python_type)[0]
    return python_type is str


def is_unbounded_annotated_str(
    field: Any, owner: type
) -> typing.TypeGuard[ResolvedField]:
    """Return ``True`` for a ``str`` field of ``owner`` declared by its annotation with no ``max_length``.

    The annotation can carry ``field()`` or ``auto()``, or stand on a plain
    mixin of ``owner``. A ``str`` field with ``choices`` resolves to a
    ``Literal`` of strings and counts as a ``str``. ``String()``, ``Text()``,
    ``Identifier()``, ``Auto()``, the added ``id`` and a field of a class that
    ``_value_object_from_entity`` builds return ``False``.
    """
    if not isinstance(field, ResolvedField) or field.max_length is not None:
        return False
    if not field._from_annotation and not is_mixin_field(field, owner):
        return False
    return holds_one_str(field) or _holds_str_literal(field)


def is_mixin_field(field: ResolvedField, owner: type) -> bool:
    """Return whether ``field`` of ``owner`` comes from an annotation on a plain mixin."""
    # A mixin annotation goes to Pydantic with no field spec. The added ``id``
    # and a framework-built copy have none either.
    if field.identifier or vars(owner).get(FRAMEWORK_BUILT):
        return False
    return field.field_name not in getattr(owner, "__protean_field_meta__", {})


def _holds_str_literal(field: ResolvedField) -> bool:
    python_type = _sole_member(field._python_type)
    if typing.get_origin(python_type) is not typing.Literal:
        return False
    return all(isinstance(value, str) for value in typing.get_args(python_type))


def generated_uuid_text_length(
    field: Any, config: typing.Mapping[str, Any]
) -> int | None:
    """Return 36 when Protean generates ``field``'s value as UUID text, else ``None``.

    The field is an identifier with no ``max_length`` of its own: the added
    ``id``, an ``auto`` identifier annotated ``str``, or an ``Auto`` or
    ``Identifier`` identifier with no default. The identity strategy and type
    are the field's own when it sets them, and ``config``'s otherwise. An
    ``auto`` field annotated ``str`` holds text on every identity type.
    """
    if (
        not isinstance(field, ResolvedField)
        or not field.identifier
        or field.max_length is not None
    ):
        return None
    if field._auto_generated:
        strategy, identity_type = None, None
    elif field._annotated_auto:
        if not holds_one_str(field):
            return None
        strategy, identity_type = None, IdentityType.STRING.value
    elif field._generated_identity:
        strategy, identity_type = field._identity_strategy, field._identity_type
    else:
        return None
    strategy = strategy or config["identity_strategy"]
    identity_type = identity_type or config["identity_type"]
    if (
        strategy == IdentityStrategy.UUID.value
        and identity_type == IdentityType.STRING.value
    ):
        return GENERATED_UUID_TEXT_LENGTH
    return None


def generated_identity_overflow(
    element_cls: type, values: typing.Mapping[str, Any]
) -> tuple[str, ValidationError] | None:
    """Return the identifier's name and error when its UUID text runs past 36 characters.

    ``values`` holds the field values by name: an instance's ``__dict__``, or
    the constructor's arguments when Pydantic refuses them. An integer value
    counts by the length of its text, which the column stores. The identity
    settings come from the domain that holds the element's class, whichever
    domain is active. Returns ``None`` inside ``rebuilding()``, when no domain
    holds the class, or when the identifier has no generated UUID text length.
    """
    # Imported here because these modules import this one.
    from protean.fields.spec import is_rebuilding  # noqa: PLC0415
    from protean.utils.reflection import id_field  # noqa: PLC0415

    domain = element_cls.__dict__.get(HELD_BY)
    if domain is None or is_rebuilding():
        return None
    field = id_field(element_cls)
    if field is None:
        return None
    name = field.field_name
    limit = generated_uuid_text_length(field, domain.config)
    if name is None or limit is None:
        return None
    value = values.get(name)
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or len(value) <= limit:
        return None
    message = f"String should have at most {limit} characters"
    return name, ValidationError({name: [message]}, codes=["string_too_long"])


def is_free_form_list_type(python_type: Any) -> bool:
    """Return ``True`` when ``python_type`` is a list type that declares no item type."""
    if python_type is list:
        return True
    if typing.get_origin(python_type) is not list:
        return False
    args = typing.get_args(python_type)
    return not args or _is_free_form_item(args[0])


def _schema_extra(field_info: Any) -> dict[str, Any]:
    if field_info is None:
        return {}
    extra = getattr(field_info, "json_schema_extra", None) or {}
    return extra if isinstance(extra, dict) else {}


def _read_constraint_metadata(field: "ResolvedField", metadata: list[Any]) -> None:
    """Copy the length and value bounds in ``FieldInfo.metadata`` onto ``field``.

    A ``Gt`` goes to ``greater_than`` and an ``Lt`` to ``less_than``, so an
    exclusive bound stays exclusive.
    """
    for m in metadata:
        if isinstance(m, MaxLen):
            field.max_length = m.max_length
        elif isinstance(m, MinLen):
            field.min_length = m.min_length
        elif isinstance(m, Ge):
            field.min_value = m.ge
        elif isinstance(m, Gt):
            field.greater_than = m.gt
        elif isinstance(m, Le):
            field.max_value = m.le
        elif isinstance(m, Lt):
            field.less_than = m.lt


_BOUND_METADATA = (
    (Ge, "min_value", "ge"),
    (Gt, "greater_than", "gt"),
    (Le, "max_value", "le"),
    (Lt, "less_than", "lt"),
)


def _check_bounds(field: "ResolvedField", metadata: list[Any]) -> None:
    """Raise ``ValidationError`` keyed on a bound the IR cannot write as JSON.

    A Pydantic constraint such as ``Field(le=...)`` never passes through
    ``FieldSpec``, so the bound is checked here.
    """
    # ``_read_constraint_metadata`` keeps the last bound of each kind, so this
    # reads every entry: in ``Ge(inf)`` followed by ``Ge(0)``, the kept bound is
    # 0, and the ``Ge(inf)`` still rejects every value.
    bounds = [
        (name, getattr(m, attr))
        for m in metadata
        for cls, name, attr in _BOUND_METADATA
        if isinstance(m, cls)
    ]
    if not bounds:
        # A field without bounds can have a type that is not hashable, such
        # as ``list[Annotated[int, {...}]]``, which the type lookup rejects.
        return
    python_type: Any = field._stored_type
    ir_type = ir_mapping.resolve_type_name(
        ir_mapping.unwrap_type(python_type), field.field_kind
    )
    for name, bound in bounds:
        problem = ir_mapping.bound_problem(bound, ir_type)
        if problem is not None:
            raise ValidationError({name: [problem]})


def convert_pydantic_errors(
    exc: PydanticValidationError, model: type | None = None
) -> dict[str, list[str]]:
    """Return a Pydantic ``ValidationError``'s messages as ``{field: [message]}``.

    ``flatten_field_messages`` turns a dict that a field validator raised into dotted
    keys under the field. When ``model`` is the class that raised, an error that
    Pydantic locates inside an item of a list or set field names the item, as in
    ``item 1: ...``, and one inside a dict value names its key, as in
    ``item 'k': ...``. A field validator's error, such as the boolean check on a
    ``list[int]``, sits on the whole field and names no item.
    """
    return pydantic_errors_and_codes(exc, model)[0]


def _item_prefix(error: Any, model: type | None) -> str:
    """Return the name of the list item, set item or dict value an error sits in, as ``item <name>: ``.

    A list item is named by its position. A set item is named by its value in
    ``repr`` form, because Pydantic's position for a set item changes between runs.
    A dict value is named by its key in ``repr`` form. An error on a dict key
    names no item.
    """
    loc = error["loc"]
    if model is None or len(loc) < 2:
        return ""
    finfo = getattr(model, "model_fields", {}).get(loc[0])
    if finfo is None:
        return ""
    origin = typing.get_origin(_sole_member(finfo.annotation))
    if origin is dict:
        # Pydantic locates an error on a key after the key, under ``[key]``.
        return "" if loc[2:3] == ("[key]",) else f"item {loc[1]!r}: "
    if not isinstance(loc[1], int):
        return ""
    if origin is list:
        return f"item {loc[1]}: "
    if origin is set and len(loc) == 2:
        return f"item {error['input']!r}: "
    return ""


def _is_union_branch(error: Any, model: type | None) -> bool:
    """Return whether ``error`` sits in one member of a union field such as ``dict | list``.

    Pydantic reports each failing member, and the members share one custom text.
    """
    loc = error["loc"]
    if model is None or len(loc) < 2:
        return False
    finfo = getattr(model, "model_fields", {}).get(loc[0])
    if finfo is None:
        return False
    annotation = _sole_member(finfo.annotation)
    origin = typing.get_origin(annotation)
    return origin is _types.UnionType or origin is typing.Union


def _append_text(
    errors: dict[str, list[str]],
    field: str,
    error: Any,
    model: type | None,
    text: str,
) -> None:
    message = _item_prefix(error, model) + text
    messages = errors.setdefault(field, [])
    if not (_is_union_branch(error, model) and message in messages):
        messages.append(message)


# The error text when a caller passes a value for a ``@computed`` field.
COMPUTED_VALUE_MESSAGE = (
    "is computed by a `@computed` method, so it takes no value. Remove it"
)


def _message_text(error: Any, model: type | None, name: str) -> str:
    """Return the text of ``error``, which Pydantic raised for field ``name`` of ``model``."""
    msg: str = error["msg"]
    if error["type"] == "extra_forbidden":
        field = getattr(model, _FIELDS, {}).get(name)
        return COMPUTED_VALUE_MESSAGE if field is not None and field.computed else msg
    # "is required" is the message the descriptor field system gives.
    if msg == "Field required":
        return "is required"
    # Pydantic prefixes the message of a validator's ``ValueError``.
    return msg.removeprefix("Value error, ")


def pydantic_errors_and_codes(
    exc: PydanticValidationError, model: type | None = None
) -> tuple[dict[str, list[str]], list[str]]:
    """Return the ``convert_pydantic_errors`` messages and the validators' codes.

    A field's ``error_messages`` text for the failed check replaces the check's
    default message, after the item prefix.
    """
    # ``spec`` imports this module through ``legal_types``.
    from protean.fields.spec import custom_error_text  # noqa: PLC0415

    errors: dict[str, list[str]] = {}
    codes: list[str] = []
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else "_entity"
        cause = error.get("ctx", {}).get("error")
        text = custom_error_text(model, error)
        if text is not None:
            _append_text(errors, field, error, model, text)
            if isinstance(cause, _FieldValidatorError):
                codes.extend(cause.codes)
            continue
        if isinstance(cause, _FieldValidatorError):
            prefix = _item_prefix(error, model)
            messages = flatten_field_messages(field, cause.messages)
            merge_field_messages(
                errors,
                {
                    key: [prefix + message for message in texts]
                    for key, texts in messages.items()
                },
            )
            codes.extend(cause.codes)
            continue
        msg = _message_text(error, model, field)
        errors.setdefault(field, []).append(_item_prefix(error, model) + msg)
    return errors, codes


def validation_error_from_pydantic(
    exc: PydanticValidationError, model: type | None = None
) -> ValidationError:
    """Return a Protean ``ValidationError`` with the messages and codes of ``exc``.

    When every error in ``exc`` comes from a field validator and carries the
    same ``location``, the returned error carries it too. Otherwise its
    ``location`` is ``None``. ``model`` is the class that raised, as in
    ``convert_pydantic_errors``.
    """
    errors, codes = pydantic_errors_and_codes(exc, model)
    locations = {
        cause.location if isinstance(cause, _FieldValidatorError) else None
        for error in exc.errors()
        for cause in [error.get("ctx", {}).get("error")]
    }
    location = locations.pop() if len(locations) == 1 else None
    return ValidationError(errors, codes=codes, location=location)


def enum_value_type(python_type: Any) -> type | None:
    """Return ``str`` or ``int`` for an Enum class whose values all have that type.

    It returns ``None`` for any other type. The field check refuses an Enum
    annotation whose values are not all ``str`` or all ``int``, so the adapters
    read the column type of an Enum field from it.
    """
    if not (isinstance(python_type, type) and issubclass(python_type, Enum)):
        return None
    # Iterating a ``Flag`` skips its zero-valued and composite members.
    kinds = {type(member.value) for member in python_type.__members__.values()}
    if kinds in ({str}, {int}):
        (kind,) = kinds
        return kind
    return None


def literal_value_type(literal: Any) -> type | None:
    """Return the one type every value of a ``Literal`` has, or ``None``.

    A member of an Enum whose values are all ``str`` or all ``int`` counts as
    its value's type, because the data store holds the value. A member of any
    other Enum counts as its Enum class. ``bool`` and ``int`` count as two
    types, so ``Literal[True, 1]`` gives ``None``. Each adapter checks the result against the types it maps.
    """
    # Exact type() matching keeps bool apart from int and datetime apart from date.
    # Each Enum class is resolved once, because the check scans all its members.
    python_types = {type(v) for v in typing.get_args(literal)}
    value_types = {enum_value_type(t) or t for t in python_types}
    if len(value_types) == 1:
        (value_type,) = value_types
        return value_type
    return None


def serialize_custom_value(field_obj: Any, value: Any) -> Any:
    """Return the form in which a data store holds ``value`` of ``field_obj``.

    The persistence path and query filters hand the adapter this form, so every
    adapter receives the same plain value.

    * An identifier field gives ``value`` unchanged.
    * A class that has a serializer gives the serializer's output, alone, as a
      list or set item or as a dict value, converted further as below.
    * Any other field gives an Enum member's value and a ``UUID``'s RFC 4122
      text, and converts each item of a list or tuple and each value of a dict
      the same way. A set gives a sorted list of its converted items, with
      ``-0.0`` written as ``0.0``. A filter
      string becomes the same canonical text when it parses as a UUID and the
      field holds a ``uuid.UUID``, alone, as a list item or as a dict value.
    * Any other value, and the value of a field that is not a
      ``ResolvedField``, such as a link to another entity, comes back unchanged.

    For the shadow attribute of one field of an embedded value object, the real
    field, ``field_obj.field_obj``, decides the form.
    """
    source = getattr(field_obj, "field_obj", field_obj)
    if not isinstance(source, ResolvedField) or source.identifier:
        return value
    if source._item_conversion is not None and isinstance(value, (set, frozenset)):
        return _stored_set(source, value)
    return _stored_form(
        source._serialized(value), canonical_uuid_text=_holds_uuid(source)
    )


def serializer_output(field_obj: Any, lookup_name: str, value: Any) -> Any:
    """Return a filter value with each instance of a class that has a serializer replaced by the serializer's output.

    Each member of an ``in`` collection is one whole field value. A list or a
    tuple that ``exact`` or ``in`` compares with a set field holds equal items
    once. A value of any other field comes back unchanged. For the shadow
    attribute of an embedded value object's field, the real field decides.
    """
    source = getattr(field_obj, "field_obj", field_obj)
    if not isinstance(source, ResolvedField):
        return value
    if source._conversion is None and source._item_conversion is None:
        return value
    if lookup_name == "in" and isinstance(value, (list, tuple, set, frozenset)):
        return [
            source._serialized(_distinct_set_items(source, member)) for member in value
        ]
    if lookup_name == "exact":
        value = _distinct_set_items(source, value)
    return source._serialized(value)


def whole_collection_value(field_obj: Any, value: Any) -> Any:
    """Return a collection to store in a list or set field, or to compare with one, in the field's stored form.

    A list field gives a list in the order of ``value``. A set field reads a
    list or a tuple as a set, so the result is sorted and holds equal items once.
    ``None`` and an ``F`` reference come back unchanged.
    """
    if not isinstance(value, (list, tuple, set, frozenset)):
        return value
    if _is_set_field(field_obj):
        value = _distinct_set_items(field_obj, value)
        return _stored_set(field_obj, value)
    if isinstance(value, tuple):
        value = list(value)
    return serialize_custom_value(field_obj, value)


def _distinct_set_items(field_obj: ResolvedField, value: Any) -> Any:
    """Return a list or a tuple given for a set field as a list that holds equal items once.

    The first of the equal items stays. Any other value comes back unchanged.
    """
    # Equal items can have different stored forms, such as the text of
    # ``Decimal("1.0")`` and ``Decimal("1.00")``, so this runs before the items
    # take their stored form.
    if (
        _is_set_field(field_obj)
        and isinstance(value, (list, tuple))
        and not is_converted_instance(field_obj, value)
    ):
        return _distinct(list(value))
    return value


def _stored_set(field_obj: ResolvedField, value: Any) -> list[Any]:
    """Return the sorted distinct items of a collection, each in its stored form."""
    items = _stored_set_items(
        field_obj._serialized(value), canonical_uuid_text=_holds_uuid(field_obj)
    )
    distinct = _distinct(items)
    if holds_json_items(field_obj):
        return sorted(distinct, key=_json_item_key)
    return _sorted_items(distinct)


def _json_item_key(item: Any) -> str:
    """Return the same text for equal JSON items, whatever the key order of their dicts."""
    try:
        return canonical_json(item)
    except (TypeError, ValueError):
        # A filter can pass an item outside JSON, which equals no stored item.
        return repr(item)


def _distinct(items: list[Any]) -> list[Any]:
    """Return ``items`` with each equal item once."""
    try:
        return list(dict.fromkeys(items))
    except TypeError:
        # An item such as a dict has no hash.
        distinct: list[Any] = []
        for item in items:
            if item not in distinct:
                distinct.append(item)
        return distinct


def identity_value(id_field_obj: Any, value: Any) -> Any:
    """Return *value* in the form the identifier field *id_field_obj* holds.

    - The added ``id`` gets ``_to_identity_form``, by the domain's ``identity_type``.
    - A field annotated ``uuid.UUID`` turns UUID text into a ``UUID`` on every
      domain, and rejects a value that is neither text nor a ``UUID``.
    - An ``Auto`` or ``Identifier`` field turns a ``UUID`` into its text.
    - Any other field returns *value* unchanged.

    ``None`` passes unchanged.

    Raises:
        ValidationError: The value is no valid identity for the field. The error
            names the field.
    """
    if value is None:
        return value
    field_name = getattr(id_field_obj, "field_name", None) or "id"
    try:
        if getattr(id_field_obj, "_auto_generated", False):
            return _to_identity_form(value)
        python_type = _without_optional(getattr(id_field_obj, "_python_type", None))
        if python_type is uuid.UUID or _is_uuid_literal(python_type):
            if isinstance(value, uuid.UUID):
                return value
            if not isinstance(value, str):
                raise ValueError(
                    f"A `uuid.UUID` identity must be a UUID or UUID text, not "
                    f"`{type(value).__name__}`"
                )
            return uuid.UUID(value)
    except ValueError as exc:
        raise ValidationError({field_name: [str(exc)]}) from exc
    if (
        getattr(id_field_obj, "field_kind", None) in ("auto", "identifier")
        and not getattr(id_field_obj, "_annotated_auto", False)
        and isinstance(value, uuid.UUID)
    ):
        return str(value)
    return value


def stored_identity(field_obj: Any, value: Any) -> Any:
    """Return *value* in the form a data store holds the added ``id``, or a link to one.

    On an ``integer`` domain, digit text becomes an ``int``. Any other value, and
    the value of any other field, is unchanged.
    """
    if not isinstance(value, str) or not current_domain:
        return value
    if current_domain.config["identity_type"] != IdentityType.INTEGER.value:
        return value
    reference = getattr(field_obj, "reference", None)
    if reference is not None:
        # ``to_cls`` is a class name until the domain resolves it.
        if isinstance(reference.to_cls, str):
            return value
        field_obj = id_field(reference.to_cls)
    if not getattr(field_obj, "_auto_generated", False):
        return value
    try:
        return _to_integer_identity(value)
    except ValueError:
        return value


def _is_uuid_literal(python_type: Any) -> bool:
    """Return whether ``python_type`` is the ``Literal`` of a ``uuid.UUID`` field with ``choices``."""
    return typing.get_origin(python_type) is typing.Literal and all(
        isinstance(choice, uuid.UUID) for choice in typing.get_args(python_type)
    )


def holds_one_uuid(field_obj: Any) -> bool:
    """Return whether ``field_obj`` is a field that holds one ``uuid.UUID`` and is not an identifier."""
    return (
        isinstance(field_obj, ResolvedField)
        and not field_obj.identifier
        and _without_optional(field_obj._stored_type) is uuid.UUID
    )


def _holds_uuid(field_obj: ResolvedField) -> bool:
    """Return whether the field holds a ``UUID``, alone, as a list item or as a dict value."""
    if _without_optional(field_obj._stored_type) is uuid.UUID:
        return True
    return _without_optional(field_obj._stored_content_type) is uuid.UUID


def _stored_form(value: Any, *, canonical_uuid_text: bool) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, str) and canonical_uuid_text:
        # A SQL ``GUID`` column parses a filter string, so an uppercase or
        # unhyphenated UUID matches there. The memory and Elasticsearch stores
        # compare the text, so they need the one form the write path stores.
        try:
            return str(uuid.UUID(value))
        except ValueError:
            return value
    if isinstance(value, list):
        return [
            _stored_form(item, canonical_uuid_text=canonical_uuid_text)
            for item in value
        ]
    if isinstance(value, (set, frozenset)):
        return _sorted_items(
            _stored_set_items(value, canonical_uuid_text=canonical_uuid_text)
        )
    if isinstance(value, tuple):
        return tuple(
            _stored_form(item, canonical_uuid_text=canonical_uuid_text)
            for item in value
        )
    if isinstance(value, dict):
        return {
            key: _stored_form(item, canonical_uuid_text=canonical_uuid_text)
            for key, item in value.items()
        }
    return value


def _stored_set_items(items: Iterable[Any], *, canonical_uuid_text: bool) -> list[Any]:
    return [
        # ``-0.0`` equals ``0.0`` and has another JSON text. Adding ``0.0``
        # drops the sign.
        item + 0.0
        if isinstance(item, float)
        else _stored_form(item, canonical_uuid_text=canonical_uuid_text)
        for item in items
    ]


def _sorted_items(items: list[Any]) -> list[Any]:
    """Return ``items`` sorted, by their repr when the items do not compare.

    Two equal sets can iterate in different orders, so a set is stored in a
    fixed order for its exact filter to match the stored list.
    """
    try:
        return sorted(items)
    except TypeError:
        return sorted(items, key=repr)
