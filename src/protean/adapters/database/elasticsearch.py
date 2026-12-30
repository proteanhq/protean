"""The Elasticsearch database provider, with its DAO, database model and lookups."""

import decimal
import functools
import json
import logging
import operator
import struct
import types
import typing
from collections.abc import Mapping as TypingMapping
from collections.abc import Sequence
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import time as _time
from datetime import timedelta as _timedelta
from enum import Enum
from typing import Any as _Any
from typing import override
from uuid import UUID

from elasticsearch import Elasticsearch
from elasticsearch import dsl as elasticsearch_dsl
from elasticsearch.dsl import (
    Boolean as ESBoolean,
)
from elasticsearch.dsl import (
    Date as ESDate,
)
from elasticsearch.dsl import (
    Document,
    Index,
    Keyword,
    Mapping,
    Search,
    Text,
    query,
)
from elasticsearch.dsl import (
    Double as ESDouble,
)
from elasticsearch.dsl import (
    Float as ESFloat,
)
from elasticsearch.dsl import (
    Integer as ESInteger,
)
from elasticsearch.dsl import (
    Long as ESLong,
)
from elasticsearch.dsl import (
    Nested as ESNested,
)
from elasticsearch.dsl._sync.document import IndexMeta
from elasticsearch.exceptions import ConflictError, NotFoundError

from protean.core.database_model import (
    BaseDatabaseModel,
    string_renames,
    value_object_from_columns,
)
from protean.core.queryset import Record, ResultSet
from protean.core.value_object import BaseValueObject
from protean.exceptions import (
    ConfigurationError,
    DatabaseError,
    ExpectedVersionError,
    IncorrectUsageError,
    ObjectNotFoundError,
)
from protean.fields.association import _ReferenceField
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import (
    ValueObject,
    _ShadowField,
    embedded_value_object_cls,
)
from protean.fields.resolved import (
    ResolvedField,
    _without_optional,
    enum_value_type,
    holds_json_items,
    identity_value,
    is_free_form_list,
    is_list_or_set_field,
    json_form,
    literal_value_type,
)
from protean.fields.spec import _bare_type
from protean.infra.database import owns
from protean.infra.name_translation import QueryName, query_names
from protean.infra.registry import databases
from protean.port.dao import BoundedDeletePort, DAOPort, LookupPort
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    SessionProtocol,
)
from protean.utils import _fully_qualified_name
from protean.utils.class_form import (
    FRAMEWORK_BUILT,
    PASSED_KEYWORDS,
    register_class_statement,
)
from protean.utils.container import Options
from protean.utils.from_dict import build_from_dict
from protean.utils.globals import current_uow
from protean.utils.query import F, Q, RegisterLookupMixin, split_lookup_key
from protean.utils.reflection import id_field, value_object_fields

if typing.TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain

logger = logging.getLogger(__name__)

# A custom database model overrides these mappings to tune a field, such as
# with an analyzer or a multi-field.
_PYTHON_TYPE_TO_ES: dict[type, type[elasticsearch_dsl.Field]] = {
    str: Keyword,
    int: ESInteger,
    float: ESFloat,
    # A decimal is stored as text, which keeps every digit. A range filter or a
    # sort needs a custom model that maps the field to a numeric type.
    decimal.Decimal: Keyword,
    bool: ESBoolean,
    # Elasticsearch has no time or duration type. A time is stored as its ISO
    # 8601 text and a timedelta as its whole number of microseconds.
    _time: Keyword,
    _timedelta: ESLong,
}

# The mapping types Elasticsearch compares and sorts as numbers.
_NUMERIC_ES_TYPES = frozenset(
    {
        "byte",
        "double",
        "float",
        "half_float",
        "integer",
        "long",
        "scaled_float",
        "short",
        "unsigned_long",
    }
)

_ONE_MICROSECOND = _timedelta(microseconds=1)

# Lucene indexes a term of at most 32766 bytes, so a ``keyword`` field refuses a
# longer text.
_KEYWORD_MAX_BYTES = 32766


def _decimal_text(value: decimal.Decimal) -> str:
    """Return the one text that stands for ``value`` in a document.

    Equal values give the same text: no exponent, no trailing zeros after the
    point, and ``0`` for every zero.

    Raises:
        DatabaseError: The text is longer than a ``keyword`` field can index.
    """
    # ``== 0`` raises on a signaling NaN.
    if value.is_zero():
        return "0"
    # A short value such as ``1E+500000000`` would fill the memory with zeros, so
    # its exponent is checked before the text is built.
    if not _has_huge_exponent(value):
        # A subclass can format itself in another way. ``normalize()`` rounds to
        # the context's precision, so the zeros are stripped from the text.
        text = decimal.Decimal.__format__(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        # Each character of the text is one byte in UTF-8.
        if len(text) <= _KEYWORD_MAX_BYTES:
            return text
    _, digits, exponent = value.as_tuple()
    raise DatabaseError(
        f"Elasticsearch cannot hold a Decimal with {len(digits)} digits and the "
        f"exponent {exponent}: its text is longer than {_KEYWORD_MAX_BYTES} characters."
    )


def _has_huge_exponent(value: decimal.Decimal) -> bool:
    """Return whether the exponent of ``value`` alone makes its text too long to index."""
    exponent = value.as_tuple().exponent
    return isinstance(exponent, int) and (
        exponent > _KEYWORD_MAX_BYTES or value.adjusted() < -_KEYWORD_MAX_BYTES
    )


def _refuse_non_finite(value: _Any) -> None:
    """Raise ``DatabaseError`` when ``value`` is a ``Decimal`` that is no finite number.

    Each item of a list or tuple and each value of a dict is checked too.
    """
    if isinstance(value, decimal.Decimal) and not value.is_finite():
        raise DatabaseError(
            f"Elasticsearch cannot store the Decimal {value}: it is no finite number."
        )
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            _refuse_non_finite(item)


def _numbers_as_decimals(value: _Any) -> _Any:
    """Return ``value`` with each ``int`` and ``float`` as a ``Decimal``.

    A number alone, in a list or tuple, or as a dict value is converted. A
    ``bool`` and any other value come back unchanged.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # ``str()`` gives the shortest digits of a float, such as ``0.1``.
        return decimal.Decimal(str(value))
    if isinstance(value, (list, tuple)):
        return [_numbers_as_decimals(item) for item in value]
    if isinstance(value, dict):
        return {key: _numbers_as_decimals(item) for key, item in value.items()}
    return value


def _es_stored_value(value: _Any) -> _Any:
    """Return ``value`` in the form an Elasticsearch document holds it.

    A ``time`` gives its ISO 8601 text and a ``timedelta`` its whole number of
    microseconds. A ``Decimal`` gives its exact text and ``bytes`` give their
    base64 text. Each item of a list or tuple is converted the same way. Any
    other value comes back unchanged.
    """
    if isinstance(value, bytes):
        return json_form(value)
    if isinstance(value, decimal.Decimal):
        return _decimal_text(value)
    if isinstance(value, _time):
        return value.isoformat()
    if isinstance(value, _timedelta):
        # Floor division of two timedeltas is exact, negative values included.
        return value // _ONE_MICROSECOND
    if isinstance(value, (list, tuple)):
        return [_es_stored_value(item) for item in value]
    return value


def _held_value_type(field_obj: _Any) -> _Any:
    """Return the type of the values ``field_obj`` holds, or ``None``.

    The field holds a value alone, as the item of a list or set, or as the
    value of a dict, each of which can be Optional. A field with ``choices``
    holds the one type its choices share, or ``None`` when they share none. A
    shadow field answers for the field it stands for, and a link for the
    identifier it holds.
    """
    held = _held_annotation(field_obj)
    if typing.get_origin(held) is typing.Literal:
        return literal_value_type(held)
    return held


def _holds_one_decimal(field_obj: _Any) -> bool:
    """Return whether ``field_obj`` holds one ``Decimal``, optional or not.

    A ``type`` statement or a ``NewType`` over ``Decimal`` counts too. A list,
    set or dict of ``Decimal`` returns ``False``.
    """
    value_field = _value_field(field_obj)
    if value_field is None:
        return False
    held = _bare_type(_core_annotation(value_field))
    if typing.get_origin(held) is typing.Literal:
        held = literal_value_type(held)
    return held is decimal.Decimal


def _value_field(field_obj: _Any) -> ResolvedField | None:
    """Return the field that declares the value ``field_obj`` holds, or ``None``.

    A shadow field gives the field it stands for, and a link the identifier it
    holds.
    """
    if isinstance(field_obj, _ShadowField):
        field_obj = field_obj.field_obj
    if isinstance(field_obj, _ReferenceField):
        field_obj = _linked_identifier(field_obj)
    return field_obj if isinstance(field_obj, ResolvedField) else None


def _held_annotation(field_obj: _Any) -> _Any:
    """Return the annotation of the values ``field_obj`` holds, such as a ``Literal``, or ``None``."""
    field_obj = _value_field(field_obj)
    if field_obj is None:
        return None
    python_type = _resolve_python_type(field_obj)
    if python_type in (list, set, dict):
        return _without_optional(field_obj._stored_content_type)
    if python_type is typing.Literal:
        return _core_annotation(field_obj)
    return python_type


def _linked_identifier(link: _ReferenceField) -> _Any:
    """Return the identifier field of the entity ``link`` points to, or ``None``.

    The target is unknown while it is still a class name.
    """
    to_cls = link.reference.to_cls
    return None if isinstance(to_cls, str) else id_field(to_cls)


def _held_time_type(field_obj: _Any) -> type | None:
    """Return ``time`` or ``timedelta`` when ``field_obj`` holds one, else ``None``."""
    python_type = _held_value_type(field_obj)
    return python_type if python_type in (_time, _timedelta) else None


def _client_json_form(value: _Any) -> _Any:
    """Return ``value`` with each value object, ``bytes`` and ``Decimal`` in a form JSON holds.

    The Elasticsearch client serializes no value object and no ``bytes``, and
    writes a ``Decimal`` as a float. A value alone, in a list or tuple, or in a
    dict is converted.
    """
    if isinstance(value, (BaseValueObject, bytes)):
        return json_form(value)
    if isinstance(value, decimal.Decimal):
        return _decimal_text(value)
    if isinstance(value, (list, tuple)):
        return [_client_json_form(item) for item in value]
    if isinstance(value, dict):
        return {key: _client_json_form(item) for key, item in value.items()}
    return value


def _es_stored_field_value(field_obj: _Any, value: _Any) -> _Any:
    """Return the value of ``field_obj`` in the form a document holds it.

    Only a field that holds a ``time`` or a ``timedelta`` has those values
    converted, so ``_loaded_value`` can turn every converted value back. A dict
    field has each of its values converted. In any other field, a value object
    becomes its ``to_dict()`` object, ``bytes`` become base64 text, a ``Decimal``
    becomes its exact text, and any other value comes back unchanged. In a field
    that holds a ``Decimal``, an ``int`` or ``float`` becomes that text too. In a
    field that holds an ``int`` or ``float``, every value comes back unchanged.

    Raises:
        DatabaseError: ``value`` is a ``Decimal`` that is no finite number, or
            holds one in a list, tuple or dict. A field that holds no ``int`` or
            ``float`` also refuses a ``Decimal`` whose text is longer than a
            ``keyword`` field can index. Neither check reads a ``Decimal``
            inside a value object.
    """
    held = _held_value_type(field_obj)
    if held is decimal.Decimal:
        value = _numbers_as_decimals(value)
    _refuse_non_finite(value)
    if held in (int, float):
        # The client writes a ``Decimal`` as the JSON number these fields load.
        return value
    if _held_time_type(field_obj) is None:
        return _client_json_form(value)
    if isinstance(value, dict):
        return {key: _es_stored_value(item) for key, item in value.items()}
    return _es_stored_value(value)


def _loaded_scalar(value_type: type, value: _Any) -> _Any:
    if value_type is _timedelta and isinstance(value, int):
        return _timedelta(microseconds=value)
    if value_type is _time and isinstance(value, str):
        return _time.fromisoformat(value)
    if value_type is _date:
        return _loaded_date(value)
    if value_type is decimal.Decimal:
        return _loaded_decimal(value)
    return value


def _loaded_decimal(value: _Any) -> _Any:
    """Return stored text or a stored number as a ``Decimal``, or ``value`` unchanged when it holds none.

    An index can hold JSON numbers in documents that no save has rewritten.
    """
    if isinstance(value, str):
        try:
            return decimal.Decimal(value)
        except decimal.InvalidOperation:
            # Text that holds no number reaches the field's own validation.
            return value
        except ValueError:
            # A Python built without the C ``_decimal`` module applies its limit on
            # integer text to a ``Decimal`` too. The limit skips a tuple of digits.
            return _decimal_from_digits(value)
    return _numbers_as_decimals(value)


def _decimal_from_digits(text: str) -> decimal.Decimal:
    """Return the ``Decimal`` for text in the form ``_decimal_text`` gives."""
    whole, _, fraction = text.removeprefix("-").partition(".")
    digits = tuple(int(digit) for digit in whole + fraction)
    return decimal.Decimal((int(text.startswith("-")), digits, -len(fraction)))


def _loaded_date(value: _Any) -> _Any:
    """Return stored ISO 8601 text as a ``date``, or ``value`` unchanged when it holds none.

    A ``Literal`` of dates accepts no text, which a ``date`` field takes.
    """
    if isinstance(value, str):
        try:
            return _date.fromisoformat(value)
        except ValueError:
            # Text that holds no plain date reaches the field's own validation.
            return value
    return value


def _loaded_value(field_obj: _Any, value: _Any) -> _Any:
    """Return a stored value in the form the field accepts.

    A field that holds a ``timedelta`` gets each stored number of microseconds
    back as a ``timedelta``, because the field reads a bare number as seconds.
    A field that holds a ``time`` gets each ISO 8601 text back as a ``time``.
    A field with ``date`` choices gets each ISO 8601 text back as a ``date``.
    A field that holds a ``Decimal`` gets each text or number back as a
    ``Decimal``.
    Items of a list and values of a dict are converted the same way.
    """
    value_type = _held_value_type(field_obj)
    if value_type not in (_time, _timedelta, _date, decimal.Decimal):
        return value
    # A plain ``date`` field parses ISO text itself, and ``only()`` returns
    # its value as stored.
    if (
        value_type is _date
        and typing.get_origin(_held_annotation(field_obj)) is not typing.Literal
    ):
        return value
    if isinstance(value, list):
        return [_loaded_scalar(value_type, item) for item in value]
    if isinstance(value, dict):
        return {key: _loaded_scalar(value_type, item) for key, item in value.items()}
    return _loaded_scalar(value_type, value)


# A UTF-8 character takes up to 4 bytes, so a longer string can overflow a
# ``keyword`` field.
_KEYWORD_MAX_CHARS = _KEYWORD_MAX_BYTES // 4


@functools.cache
def _wildcard_field_class() -> type[elasticsearch_dsl.Field]:
    """Return the DSL field class that maps to the ``wildcard`` type."""
    wildcard: type[elasticsearch_dsl.Field] | None = getattr(
        elasticsearch_dsl, "Wildcard", None
    )
    if wildcard is not None:
        return wildcard
    # elasticsearch-py added ``Wildcard`` in 8.19.2, above the 8.18 floor.
    return type("Wildcard", (elasticsearch_dsl.Field,), {"name": "wildcard"})


def _text_with_wildcard_subfield() -> Text:
    """Return a ``text`` field with a ``wildcard`` sub-field named ``keyword``."""
    return Text(fields={"keyword": _wildcard_field_class()()})


def _core_annotation(field_obj: ResolvedField) -> _Any:
    """Return a field's stored annotation without its optional unions and ``Annotated`` wrappers."""
    # Mypy widens the type of ``typing.get_origin(...)`` beyond ``type | None``.
    python_type: _Any = field_obj._stored_type
    origin = typing.get_origin(python_type)
    # Annotations and optional unions can nest at any depth, such as
    # ``Annotated[str | None, ...] | None``.
    while origin in (typing.Annotated, types.UnionType, typing.Union):
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        if not args:
            break
        python_type = args[0]
        origin = typing.get_origin(python_type)
    return python_type


def _resolve_python_type(field_obj: ResolvedField) -> _Any:
    """Return the base Python type of a field, without its union, annotation or generic arguments."""
    python_type = _core_annotation(field_obj)
    origin = typing.get_origin(python_type)
    return python_type if origin is None else origin


# The value types of a ``choices`` field that map to a type of their own.
_CHOICES_VALUE_TYPE_TO_ES: dict[type, type[elasticsearch_dsl.Field]] = {
    int: ESInteger,
    float: ESFloat,
    bool: ESBoolean,
    _date: ESDate,
    _datetime: ESDate,
    _timedelta: ESLong,
}

_INT32_RANGE = range(-(2**31), 2**31)
_INT64_RANGE = range(-(2**63), 2**63)


def _choices_field_class(literal: _Any) -> type[elasticsearch_dsl.Field]:
    """Return the DSL field class that stores each value of a ``choices`` ``Literal`` exactly.

    ``int`` choices take ``integer``, or ``long`` when a choice needs 64 bits,
    or ``keyword`` when one needs more. ``float`` choices take ``float``, or
    ``double`` when a choice has no exact 32-bit form. ``datetime`` choices
    take ``date``, or ``keyword`` when a choice has a part finer than a
    millisecond. ``timedelta`` choices take ``long``, or ``keyword`` when a
    choice holds more microseconds than 64 bits can.
    """
    value_type = literal_value_type(literal)
    if value_type is None:
        return Keyword
    values = [v.value if isinstance(v, Enum) else v for v in typing.get_args(literal)]
    if value_type is int:
        if all(v in _INT32_RANGE for v in values):
            return ESInteger
        return ESLong if all(v in _INT64_RANGE for v in values) else Keyword
    if value_type is float and not all(_exact_as_float32(v) for v in values):
        return ESDouble
    # ``date`` indexes a datetime to the millisecond.
    if value_type is _datetime and any(v.microsecond % 1000 for v in values):
        return Keyword
    if value_type is _timedelta and not all(
        _es_stored_value(v) in _INT64_RANGE for v in values
    ):
        return Keyword
    return _CHOICES_VALUE_TYPE_TO_ES.get(value_type, Keyword)


def _exact_as_float32(value: float) -> bool:
    """Return whether a 32-bit float holds ``value`` unchanged."""
    try:
        narrowed: float = struct.unpack("f", struct.pack("f", value))[0]
    except OverflowError:
        return False
    return narrowed == value


def _needs_wildcard_subfield(field_obj: _Any) -> bool:
    """Return whether a string field can hold a value too long for a ``keyword`` field.

    This holds for a string field with no ``choices`` that is not an identifier
    and has no ``max_length``, or a ``max_length`` over 8191.
    """
    if isinstance(field_obj, _ShadowField):
        return _needs_wildcard_subfield(field_obj.field_obj)
    if not isinstance(field_obj, ResolvedField):
        return False
    if getattr(field_obj, "identifier", False):
        return False
    if getattr(field_obj, "field_kind", "standard") in ("identifier", "auto"):
        return False
    if _resolve_python_type(field_obj) is not str:
        return False
    max_length = _max_length(field_obj)
    return max_length is None or max_length > _KEYWORD_MAX_CHARS


def _holds_text_items(field_obj: _Any) -> bool:
    """Return whether a list or set field holds ``str``, ``uuid.UUID`` or ``str`` Enum items.

    An item with ``str`` choices counts too. Such a field maps to ``text`` with
    a ``wildcard`` sub-field named ``keyword``. A list of ``Decimal`` gives
    ``False``, because ``_decimal_items_query`` reads its items.
    """
    if isinstance(field_obj, _ShadowField):
        field_obj = field_obj.field_obj
    if not is_list_or_set_field(field_obj):
        return False
    item_type = _held_value_type(field_obj)
    return item_type in (str, UUID) or enum_value_type(item_type) is str


def _max_length(field_obj: ResolvedField) -> int | None:
    """Return the field's ``max_length``, or ``None`` when it declares none."""
    max_length = getattr(field_obj, "max_length", None)
    if isinstance(max_length, int):
        return max_length

    # ``ResolvedField`` reads no ``max_length`` from an ``Annotated`` arm of a
    # union, such as ``Annotated[str, Field(max_length=100)] | None``.
    for arm in typing.get_args(field_obj._python_type):
        if typing.get_origin(arm) is not typing.Annotated:
            continue
        for marker in typing.get_args(arm)[1:]:
            for item in [marker, *getattr(marker, "metadata", ())]:
                arm_max_length = getattr(item, "max_length", None)
                if isinstance(arm_max_length, int):
                    return arm_max_length
    return None


def _es_resolved_field_mapping(
    field_obj: ResolvedField,
) -> "elasticsearch_dsl.Field | None":
    """Return the Elasticsearch field for a ``ResolvedField``."""
    if field_obj.identifier:
        return Keyword()

    python_type = _resolve_python_type(field_obj)

    # A field with ``choices`` resolves to a ``Literal``. It maps by the type
    # its values share, and a ``str`` field with ``choices`` stays ``keyword``
    # instead of taking the wildcard mapping below.
    if python_type is typing.Literal:
        return _choices_field_class(_core_annotation(field_obj))()

    # The document holds an Enum member's value. An Enum with ``str`` values
    # is no ``str`` type, so it takes the ``keyword`` fallback below.
    if enum_value_type(python_type) is int:
        return ESInteger()

    if _needs_wildcard_subfield(field_obj):
        return _text_with_wildcard_subfield()

    # Dynamic mapping would make a date-shaped first item turn the field into a
    # ``date``, and would leave a long item out of the ``keyword`` sub-field.
    if _holds_text_items(field_obj):
        return _text_with_wildcard_subfield()

    if python_type in (_datetime, _date):
        return ESDate()

    # ``ESObject(enabled=False)`` breaks the serialization of plain values. A
    # set is stored as a list.
    if python_type in (dict, list, set):
        return None

    return _PYTHON_TYPE_TO_ES.get(python_type, Keyword)()


def _es_field_mapping_for(field_obj: _Any) -> "elasticsearch_dsl.Field | None":
    """Return the Elasticsearch field for a Protean field.

    A dict field returns ``None``, and so does a list or set field for which
    ``_holds_text_items`` is false. Elasticsearch maps these fields dynamically.
    """
    if isinstance(field_obj, _ShadowField):
        inner = field_obj.field_obj
        # A value object nested in a stored column is an object, which
        # Elasticsearch maps dynamically.
        if isinstance(inner, ValueObject) or embedded_value_object_cls(inner):
            return None
        return _es_field_mapping_for(inner)

    if isinstance(field_obj, ResolvedField):
        return _es_resolved_field_mapping(field_obj)

    if isinstance(field_obj, _ReferenceField):
        return Keyword()

    if isinstance(field_obj, ValueObjectList):
        return ESNested()

    return Keyword()


def _hits_total(response: _Any) -> int:
    """Return the total hit count of a search response.

    The elasticsearch stubs type ``response.hits`` as ``List[Hit]``, without
    the ``total`` attribute that Elasticsearch adds to it.
    """
    return int(response.hits.total.value)


operators = {
    "exact": "__eq__",
    "iexact": "ilike",
    "contains": "contains",
    "icontains": "ilike",
    "startswith": "startswith",
    "endswith": "endswith",
    "gt": "__gt__",
    "gte": "__ge__",
    "lt": "__lt__",
    "lte": "__le__",
    "in": "in_",
    "overlap": "overlap",
    "any": "any",
}


# The metadata fields Elasticsearch adds to every index. It refuses an index
# mapping that defines one again.
_METADATA_FIELDS = frozenset(
    {
        "_data_stream_timestamp",
        "_doc_count",
        "_feature",
        "_field_names",
        "_id",
        "_ignored",
        "_index",
        "_nested_path",
        "_routing",
        "_seq_no",
        "_source",
        "_tier",
        "_version",
    }
)


class _ElasticsearchModelMeta(IndexMeta):
    """Refuse an inner ``Meta`` and hand class keywords to ``__init_subclass__``.

    ``Document``'s metaclass removes ``Meta`` from the namespace and passes no
    keywords on, so ``OptionsMixin`` would see neither.
    """

    _registers_after_creation = True

    def __new__(
        mcs, name: str, bases: tuple[type, ...], attrs: dict[str, _Any], **kwargs: _Any
    ) -> "_ElasticsearchModelMeta":
        if "Meta" in attrs:
            raise ConfigurationError(
                f"`{name}` declares an inner `class Meta:`. Protean takes options "
                f"as class keywords on the class statement, or as decorator "
                f"arguments."
            )
        if kwargs:
            attrs[PASSED_KEYWORDS] = kwargs
        cls = typing.cast(
            "_ElasticsearchModelMeta", super().__new__(mcs, name, bases, attrs)
        )
        register_class_statement(cls)
        return cls


class ElasticsearchModel(
    Document, BaseDatabaseModel, metaclass=_ElasticsearchModelMeta
):
    """The database model for an Elasticsearch index.

    The class satisfies ``DatabaseModelPort`` structurally. Subclassing the
    port raises a metaclass conflict ``TypeError``, because the metaclasses of
    ``Document`` and ``Protocol`` are unrelated.
    """

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    # The fields whose lookups (all but ``isnull``) and sorts read the
    # ``.keyword`` sub-field.
    # ``ESDatabase.model_for`` sets it on each model class it builds.
    _keyword_fields: typing.ClassVar[set[str]]
    # The string fields Protean builds as ``text`` with a ``wildcard`` sub-field.
    # ``ESDatabase.model_for`` sets it on each model class it builds.
    _wildcard_fields: typing.ClassVar[set[str]]
    # The list and set fields whose ``contains`` reads the ``.keyword``
    # sub-field of their string items.
    # ``ESDatabase.model_for`` sets it on each model class it builds.
    _text_item_fields: typing.ClassVar[set[str]]

    @classmethod
    @override
    def _declared_renames(cls, model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
        """Read ``name = "full_name"`` as a rename of ``name``.

        An elasticsearch-dsl field declares a type and reports no rename.
        """
        return string_renames(model_cls)

    @classmethod
    @override
    def _check_declarations(cls, model_cls: type[BaseDatabaseModel]) -> None:
        """Refuse a stored name that Elasticsearch reserves for its metadata.

        Raises:
            IncorrectUsageError: ``model_cls`` renames an attribute to the name
                of a metadata field, such as ``_version`` or ``_id``.
        """
        for name, stored in sorted(string_renames(model_cls).items()):
            if stored in _METADATA_FIELDS:
                raise IncorrectUsageError(
                    f"Database Model `{model_cls.__name__}` stores `{name}` "
                    f"under `{stored}`, a name Elasticsearch reserves for its "
                    f"own metadata. Give `{name}` another stored name."
                )

    @classmethod
    @override
    def _version_stored_name(cls) -> str:
        # Elasticsearch reserves ``_version`` for its own metadata.
        return "entity_version"

    @classmethod
    @override
    def from_entity(cls, entity: _Any) -> "ElasticsearchModel":
        item_dict = cls._entity_to_dict(entity)
        names = query_names(cls)
        for name in names.names.values():
            item_dict[name.stored] = _es_stored_field_value(
                name.field, item_dict[name.stored]
            )

        # Elasticsearch stores the document identity in ``meta.id``.
        id_field_obj = id_field(cls.meta_.part_of)
        assert id_field_obj is not None and id_field_obj.field_name is not None
        identity = item_dict[names.stored_name(id_field_obj.field_name)]

        model_obj = cls(**item_dict)
        assert model_obj.meta is not None
        # Elasticsearch holds the document id as text.
        model_obj.meta.id = str(identity) if isinstance(identity, UUID) else identity

        return model_obj

    @classmethod
    @override
    def to_entity(cls, item: "ElasticsearchModel") -> _Any:
        item_dict: dict[str, _Any] = {}

        # The default ``skip_empty=True`` drops an empty list, which a list or
        # set field refuses as a missing value.
        values = item.to_dict(skip_empty=False)
        names = query_names(cls)
        for name in names.names.values():
            if not name.is_path and not name.field.computed:
                item_dict[name.python_name] = _loaded_value(
                    name.field, values.get(name.stored)
                )

        def read(path: str) -> _Any:
            name = names.resolve(path)
            return _loaded_value(name.field, values.get(name.stored))

        for field_name, field_obj in value_object_fields(cls.meta_.part_of).items():
            if not field_obj.computed:
                item_dict[field_name] = value_object_from_columns(field_obj, read)

        assert item.meta is not None
        identifier = cls._identity_from_meta(item.meta.id)

        # Elasticsearch stores the document identity in ``meta.id``.
        id_field_obj = id_field(cls.meta_.part_of)
        assert id_field_obj is not None
        id_field_name = id_field_obj.field_name
        assert id_field_name is not None
        item_dict[id_field_name] = identifier

        # The entity version is the regular field ``entity_version``, because
        # Elasticsearch reserves ``_version``.
        if hasattr(cls.meta_.part_of, "_version"):
            version_value = values.get("entity_version", -1)
            item_dict["_version"] = version_value

        entity_obj = build_from_dict(cls.meta_.part_of, item_dict, rebuild=True)

        return entity_obj

    @classmethod
    def _identity_from_meta(cls, meta_id: _Any) -> _Any:
        """Return ``meta_id``, which Elasticsearch holds as text, as the entity's identity.

        ``identity_value`` converts the text, so the added ``id`` on a ``uuid``
        domain gets a ``UUID``. A ``Decimal`` identifier gets a ``Decimal``. A
        subclass for another identity form overrides this method.
        """
        id_field_obj = id_field(cls.meta_.part_of)
        if id_field_obj is None:
            return meta_id
        if _held_value_type(id_field_obj) is decimal.Decimal:
            return _loaded_decimal(meta_id)
        return identity_value(id_field_obj, meta_id)

    @classmethod
    @override
    def to_records(cls, items: list[_Any], fields: list[str]) -> list[Record]:
        """Build read-only ``Record`` objects, with the identity read from ``meta.id``.

        Every other field comes from ``_source``.
        """
        entity_name = cls.meta_.part_of.__name__
        id_field_obj = id_field(cls.meta_.part_of)
        id_name = id_field_obj.field_name if id_field_obj else None
        names = query_names(cls)
        projected = [(key, names.resolve(key)) for key in fields]

        records = []
        for item in items:
            values = item.to_dict(skip_empty=False)
            data: dict[str, _Any] = {}
            for key, name in projected:
                if key == id_name:
                    data[key] = cls._identity_from_meta(item.meta.id)
                else:
                    data[key] = _loaded_value(name.field, values.get(name.stored))
            records.append(Record(entity_name, data))
        return records


class ESSession:
    """A session whose methods do nothing, because Elasticsearch has no transactions."""

    def __init__(self, provider: "ESDatabase", new_connection: bool = False) -> None:
        self._provider = provider
        self.is_active = True

    def commit(self) -> None:
        """Do nothing: every Elasticsearch write is final when it returns."""

    def rollback(self) -> None:
        """Do nothing: Elasticsearch cannot undo a write."""

    def close(self) -> None:
        """Do nothing: the session holds no connection of its own."""


def _search(
    conn: Elasticsearch,
    model_cls: _Any,
    q: _Any,
    fields: Sequence[str] | None,
    order_by: Sequence[str],
    offset: int,
    limit: int | None,
) -> Search:
    """Return the ``Search`` for one page of ``model_cls`` documents that match ``q``.

    A ``None`` limit asks for 10000 documents starting at ``offset``. With
    Elasticsearch's default result window of 10000, any ``offset`` above 0
    then makes the search fail.
    """
    s = Search(using=conn, index=model_cls._index._name).query(q).extra(version=True)

    if fields is not None:
        s = s.source(list(fields))

    if order_by:
        s = s.sort(*(_sort_key(model_cls, key) for key in order_by))

    if limit is not None:
        s = s[offset : offset + limit]
    else:
        s = s[offset : offset + 10000]

    return s


def _sort_key(model_cls: _Any, key: str) -> str:
    """Return the ``order_by`` key that sorts on the ``.keyword`` sub-field of a text field.

    Raises:
        IncorrectUsageError: The field holds a ``Decimal`` that the model maps
            to no numeric type.
    """
    prefix = "-" if key.startswith("-") else ""
    field_name = key[len(prefix) :]
    _refuse_decimal_text_order(model_cls, field_name)
    if field_name in getattr(model_cls, "_keyword_fields", ()):
        return f"{prefix}{field_name}.keyword"
    return key


def _result_set(
    response: _Any, model_cls: _Any, offset: int, limit: int | None
) -> ResultSet:
    """Return a ``ResultSet`` of ``model_cls`` objects built from a search response."""
    model_items = []
    for hit in response.hits:
        model_obj = model_cls(**hit.to_dict())
        model_obj.meta.id = hit.meta.id
        if hasattr(hit.meta, "version"):
            model_obj.meta.version = hit.meta.version
        model_items.append(model_obj)

    return ResultSet(
        offset=offset,
        limit=limit,
        total=_hits_total(response),
        items=model_items,
    )


def _query_name(model_cls: _Any, stored_name: str) -> QueryName | None:
    """Return the query name of the attribute ``model_cls`` stores as ``stored_name``, if any."""
    if getattr(model_cls, "meta_", None) is None:
        return None
    return query_names(model_cls).by_stored.get(stored_name)


def _shown_name(model_cls: _Any, stored_name: str) -> str:
    """Return the name a query uses for ``stored_name``, for an error message."""
    found = _query_name(model_cls, stored_name)
    return stored_name if found is None else found.key


def _stored_field(model_cls: _Any, stored_name: str) -> _Any:
    """Return the field ``model_cls`` stores as ``stored_name``, or ``None``.

    A value object's attribute gives the value object's own field.
    """
    found = _query_name(model_cls, stored_name)
    if found is None:
        return None
    return getattr(found.field, "field_obj", found.field)


def _refuse_decimal_text_order(model_cls: _Any, stored_name: str) -> None:
    """Raise ``IncorrectUsageError`` when ``stored_name`` holds a ``Decimal`` that the model maps to no numeric type.

    Text order differs from number order: ``10`` comes before ``9.5``.
    """
    stored_name = stored_name.removesuffix(".keyword")
    if not _holds_one_decimal(_stored_field(model_cls, stored_name)):
        return
    mapped = model_cls._index.resolve_field(stored_name)
    if mapped is not None and mapped.name in _NUMERIC_ES_TYPES:
        return
    name = _shown_name(model_cls, stored_name)
    raise IncorrectUsageError(
        f"Elasticsearch compares the `Decimal` field `{name}` as text, so it cannot "
        f"filter `{name}` by a range or sort by it. Map `{stored_name}` to a numeric "
        f"type, such as `Double()`, in a custom model. Then recreate the index and "
        f"reindex."
    )


def _holds_value_objects(field_obj: _Any) -> bool:
    """Return whether each stored item of ``field_obj`` is a value object."""
    item_type = _without_optional(field_obj._stored_content_type)
    return isinstance(item_type, type) and issubclass(item_type, BaseValueObject)


def _refuse_whole_collection(
    dao: "ElasticsearchDAO", stored_name: str, lookup: str
) -> None:
    """Raise ``NotImplementedError`` for ``exact`` or ``in`` on a list or set field.

    Elasticsearch indexes the items of an array and keeps neither their order
    nor their duplicates, so no query compares the whole array.
    """
    if lookup not in ("exact", "in"):
        return
    field_obj = _stored_field(dao.database_model_cls, stored_name)
    if not is_list_or_set_field(field_obj):
        return
    name = _shown_name(dao.database_model_cls, stored_name)
    hint = (
        f"Use `{name}__contains` to match items, and `{name}__isnull` to match a "
        f"missing value."
    )
    if holds_json_items(field_obj):
        hint = (
            f"Compare the items in Python. Use `{name}__isnull` to match a missing "
            f"value."
        )
    elif is_free_form_list(field_obj):
        hint = (
            f"Declare its item type, such as `list[str]`, and use "
            f"`{name}__contains` to match items, and `{name}__isnull` to match a "
            f"missing value."
        )
    elif _holds_value_objects(field_obj):
        hint = (
            f"`{name}__any` and `{name}__overlap` match single values only, so "
            f"compare the value objects in Python. Use `{name}__isnull` to match a "
            f"missing value."
        )
    raise NotImplementedError(
        f"Lookup `{lookup}` on `{name}` is not supported: Elasticsearch cannot "
        f"compare a whole list or set. {hint}"
    )


def _lookup_expression(
    dao: "ElasticsearchDAO", child: tuple[str, _Any], negated: bool
) -> _Any:
    """Return the query expression for one ``(lookup key, value)`` criterion."""
    stripped_key, lookup_name = split_lookup_key(child[0])
    _refuse_whole_collection(dao, stripped_key, lookup_name)
    target = child[1]
    field_obj = _stored_field(
        dao.database_model_cls, stripped_key.removesuffix(".keyword")
    )
    if _held_value_type(field_obj) is decimal.Decimal:
        # The index holds the decimal's text, which a JSON number misses.
        target = _numbers_as_decimals(target)
    # Every lookup registered on ``ESDatabase`` is a ``DefaultLookup``, which
    # declares ``as_expression``; ``get_lookup`` returns the wider type.
    lookup_class = typing.cast(
        "type[DefaultLookup]", dao.provider.get_lookup(lookup_name)
    )
    lookup = lookup_class(
        stripped_key,
        target,
        database_model_cls=dao.database_model_cls,
    )
    expression = lookup.as_expression()
    if negated:
        assert expression is not None
        return ~expression
    return expression


def _custom_index_options(
    schema_name: str, config: TypingMapping[str, _Any]
) -> dict[str, _Any]:
    # ``schema_name`` arrives with the namespace prefix applied, and holds the
    # model's own ``schema_name`` when the model sets one. A model with a named
    # inner ``Index`` never reaches here, so that name stays as given.
    options: dict[str, _Any] = {"name": schema_name}

    if config.get("SETTINGS"):
        options["settings"] = config["SETTINGS"]

    return options


def _derived_mapping(
    model_cls: type["ElasticsearchModel"], custom_attrs: TypingMapping[str, _Any]
) -> Mapping:
    """Return the mapping, by stored name, for the attributes a custom model does not define.

    ``custom_attrs`` holds what the custom model defines. A field in it keeps
    its own mapping.
    """
    m = Mapping()
    for stored_name, name in query_names(model_cls).by_stored.items():
        if stored_name in custom_attrs:
            continue
        if name.key == "_version":
            m.field(stored_name, ESInteger())
            continue
        es_field = _es_field_mapping_for(name.field)
        if es_field is not None:
            m.field(stored_name, es_field)

    return m


class ElasticsearchDAO(DAOPort, BoundedDeletePort):
    """The DAO for Elasticsearch.

    Elasticsearch has no transactions. Each method takes the session the port
    requires, ignores it, and calls the provider's client.
    """

    # Narrowed from ``type[DatabaseModelPort]``, so ``_index``, ``meta``,
    # ``get`` and ``_keyword_fields`` type-check.
    database_model_cls: type["ElasticsearchModel"]
    # Narrowed from ``DatabasePort``, so ``get_connection()`` returns the
    # ``Elasticsearch`` client type.
    provider: "ESDatabase"

    def __init__(
        self,
        provider: "ESDatabase",
        entity_cls: type[_Any],
        database_model_cls: type["ElasticsearchModel"],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = database_model_cls.derive_schema_name()

    @override
    def __repr__(self) -> str:
        return f"ElasticsearchDAO <{self.entity_cls.__name__}>"

    def _build_filters(self, criteria: Q) -> _Any:
        """Return the Elasticsearch query for ``criteria`` and its nested nodes."""
        # A negated node negates each condition and each nested node as a whole.
        parts = [
            self._build_nested_filter(child, criteria.negated)
            if isinstance(child, Q)
            else _lookup_expression(self, child, criteria.negated)
            for child in criteria.children
        ]
        if not parts:
            return query.Q()

        # Combine from the first child. Starting from ``query.Q()``, which is
        # ``match_all``, breaks OR: ``match_all | x`` matches every document.
        combine = operator.and_ if criteria.connector == criteria.AND else operator.or_
        return functools.reduce(combine, parts)

    def _build_nested_filter(self, child: Q, negated: bool) -> _Any:
        nested = self._build_filters(child)
        return ~nested if negated else nested

    @override
    def filter(
        self,
        session: SessionProtocol,
        criteria: Q,
        *,
        offset: int = 0,
        limit: int = 10,
        order_by: Sequence[str] = (),
        with_total: bool = True,
        fields: Sequence[str] | None = None,
    ) -> ResultSet:
        """Return one page of matching documents, always with the total hit count.

        Elasticsearch returns the hit count on every response, so ``with_total``
        has no effect. ``fields`` limits ``_source`` to the selected
        attributes. The identity comes from ``meta.id``.
        """
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria.children:
            q = self._build_filters(criteria)

        s = _search(conn, self.database_model_cls, q, fields, order_by, offset, limit)

        try:
            result = _result_set(s.execute(), self.database_model_cls, offset, limit)
        except Exception as exc:
            if "No mapping found for" in str(exc) and "in order to sort on" in str(exc):
                logger.warning(
                    f"Sort field not found in mapping, retrying without sort: {exc}"
                )
                try:
                    s_no_sort = _search(
                        conn, self.database_model_cls, q, fields, (), offset, limit
                    )
                    result = _result_set(
                        s_no_sort.execute(), self.database_model_cls, offset, limit
                    )
                except Exception as retry_exc:
                    logger.exception("repository.elasticsearch.filter_retry_failed")
                    raise DatabaseError(
                        f"Database error during filtering: {retry_exc!s}",
                        original_exception=retry_exc,
                    ) from retry_exc
            else:
                logger.exception("repository.elasticsearch.filter_failed")
                raise DatabaseError(
                    f"Database error during filtering: {exc!s}",
                    original_exception=exc,
                ) from exc

        return result

    @override
    def insert(self, session: SessionProtocol, model: _Any) -> _Any:
        conn = self.provider.get_connection()

        try:
            model.save(
                refresh=True,
                index=self.database_model_cls._index._name,
                using=conn,
                # The default drops an empty list from the stored document.
                skip_empty=False,
            )
        except Exception as exc:
            logger.exception("repository.elasticsearch.create_failed")
            raise DatabaseError(
                f"Database error during creation: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def update(
        self,
        session: SessionProtocol,
        model: _Any,
        *,
        expected_version: int | None = None,
    ) -> _Any:
        """Write ``model`` over its stored document and return it.

        With ``expected_version``, Elasticsearch's ``if_seq_no`` and
        ``if_primary_term`` make the version check atomic.
        """
        conn = self.provider.get_connection()

        identifier = model.meta.id

        # The read confirms the document exists and captures its ``seq_no`` and
        # ``primary_term``.
        try:
            existing = self.database_model_cls.get(
                id=identifier, using=conn, index=self.database_model_cls._index._name
            )
        except NotFoundError as exc:
            logger.exception("repository.elasticsearch.record_not_found")
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            ) from exc

        # ``Document.get`` returns ``None`` when the response has no ``found``,
        # and the version check below must not read ``None``.
        if existing is None:
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        if expected_version is not None:
            # The 409 from the atomic check below names no versions, so this
            # check runs first to name them in the error.
            stored_version = getattr(existing, "entity_version", None)
            if stored_version != expected_version:
                raise ExpectedVersionError(
                    f"Wrong expected version: {expected_version} "
                    f"(Aggregate: {self.entity_cls.__name__}({identifier}), "
                    f"Version: {stored_version})"
                )

        try:
            save_kwargs: dict[str, _Any] = {
                "refresh": True,
                "index": self.database_model_cls._index._name,
                "using": conn,
                "skip_empty": False,
            }
            # Elasticsearch rejects the save with a 409 when another write
            # changes the document between the read and the save.
            if expected_version is not None:
                save_kwargs["if_seq_no"] = existing.meta.seq_no
                save_kwargs["if_primary_term"] = existing.meta.primary_term

            model.save(**save_kwargs)
        except ConflictError as exc:
            raise ExpectedVersionError(
                f"Wrong expected version: {expected_version} "
                f"(Aggregate: {self.entity_cls.__name__}({identifier}))"
            ) from exc
        except Exception as exc:
            logger.exception("repository.elasticsearch.update_failed")
            raise DatabaseError(
                f"Database error during update: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def update_all(
        self, session: SessionProtocol, criteria: Q, values: TypingMapping[str, _Any]
    ) -> int:
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        if not values:
            return 0

        script_lines = []
        params: dict[str, _Any] = {}
        names = query_names(self.database_model_cls)
        for position, (stored_name, field_value) in enumerate(values.items()):
            # A stored name such as ``full-name`` is no Painless identifier, so
            # the script reads each name from its parameters.
            script_lines.append(
                f"ctx._source[params.field_{position}] = params.value_{position}"
            )
            params[f"field_{position}"] = stored_name
            params[f"value_{position}"] = _es_stored_field_value(
                names.by_stored[stored_name].field, field_value
            )

        script = "; ".join(script_lines)

        try:
            response = conn.update_by_query(
                index=self.database_model_cls._index._name,
                body={
                    "query": q.to_dict() if q else {"match_all": {}},
                    "script": {"source": script, "params": params},
                },
                refresh=True,
            )

            updated: int = response.get("updated", 0)
            return updated
        except Exception as exc:
            logger.exception("repository.elasticsearch.update_all_failed")
            raise DatabaseError(
                f"Database error during update_all: {exc!s}", original_exception=exc
            ) from exc

    @override
    def delete(self, session: SessionProtocol, model: _Any) -> _Any:
        conn = self.provider.get_connection()

        try:
            model.delete(
                index=self.database_model_cls._index._name,
                using=conn,
                refresh=True,
            )
        except NotFoundError as exc:
            logger.exception("repository.elasticsearch.record_not_found")
            identifier = model.meta.id
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            ) from exc
        except Exception as exc:
            logger.exception("repository.elasticsearch.delete_failed")
            raise DatabaseError(
                f"Database error during deletion: {exc!s}", original_exception=exc
            ) from exc

        return model

    @override
    def count(self, session: SessionProtocol, criteria: Q) -> int:
        """Return the count from the ``_count`` API.

        A client error propagates unwrapped, as in the SQLAlchemy and memory
        adapters.
        """
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)
        count: int = s.count()
        return count

    @override
    def delete_top(
        self,
        session: SessionProtocol,
        criteria: Q,
        limit: int,
        order_by: str | None = None,
    ) -> int:
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)
        if order_by:
            s = s.sort(_sort_key(self.database_model_cls, order_by))
        # ``max_docs`` caps how many documents the delete-by-query removes.
        s = s.params(max_docs=limit)

        try:
            response = s.delete()

            # ``Search.delete`` leaves the index unrefreshed. The refresh lets
            # the next batch see the deletion.
            index = Index(name=self.database_model_cls._index._name, using=conn)
            index.refresh()
        except Exception as exc:
            logger.exception("repository.elasticsearch.delete_top_failed")
            raise DatabaseError(
                f"Database error during delete_top: {exc!s}", original_exception=exc
            ) from exc

        deleted: int = response.deleted
        return deleted

    @override
    def delete_all(self, session: SessionProtocol, criteria: Q | None = None) -> int:
        conn = self.provider.get_connection()

        q = elasticsearch_dsl.Q()
        if criteria and criteria.children:
            q = self._build_filters(criteria)

        s = Search(using=conn, index=self.database_model_cls._index._name).query(q)

        try:
            response = s.delete()

            # ``Search.delete`` leaves the index unrefreshed. The refresh hides
            # the deleted documents from a later read.
            index = Index(name=self.database_model_cls._index._name, using=conn)
            index.refresh()
        except Exception as exc:
            logger.exception("repository.elasticsearch.delete_all_failed")
            raise DatabaseError(
                f"Database error during delete_all: {exc!s}", original_exception=exc
            ) from exc

        deleted: int = response.deleted
        return deleted

    @override
    def has_table(self) -> bool:
        conn = self.provider.get_connection()
        # The client returns a ``HeadApiResponse``, which is truthy or falsy.
        return bool(conn.indices.exists(index=self.database_model_cls._index._name))


_DEFAULT_ES_PORT = 9200


def _index_model(model_cls: type[DatabaseModelPort]) -> type[ElasticsearchModel]:
    """Return ``model_cls`` typed as an ``ElasticsearchModel`` subclass.

    ``ESDatabase.model_for`` builds every model it returns from
    ``ElasticsearchModel``. The cast holds for each element the provider owns.
    """
    return typing.cast("type[ElasticsearchModel]", model_cls)


def _normalize_host(host: str, scheme: str) -> str:
    """Return ``host`` as a URL the client accepts.

    A host without ``://`` gets ``scheme`` and, when it has no port, port 9200.
    An ``http://`` URL without a port also gets 9200, whatever the case of its
    scheme. A URL with any other scheme is returned unchanged: the client uses
    port 443 for an ``https://`` URL without a port. A port that is present stays
    as written, even one that is not a number. The client then rejects such a
    port.
    """
    if "://" in host and not host.lower().startswith("http://"):
        return host
    if "://" not in host:
        host = f"{scheme}://{host}"
    prefix, _, rest = host.partition("://")
    netloc, slash, path = rest.partition("/")
    # A colon in credentials (``user:pass@``) or in an IPv6 literal
    # (``[::1]``) is not a port separator.
    host_part = netloc.rpartition("@")[2]
    if host_part.startswith("["):
        has_port = "]:" in host_part
    else:
        has_port = ":" in host_part
    if not has_port:
        netloc = f"{netloc}:{_DEFAULT_ES_PORT}"
    return f"{prefix}://{netloc}{slash}{path}"


class ESDatabase(RegisterLookupMixin, DatabasePort):
    """The database provider for Elasticsearch.

    Args:
        name: The provider's name in the domain config.
        domain: The domain the provider serves.
        config: The provider's config. ``database_uri`` holds the ``hosts``
            list, as a mapping or a JSON string. A string host without a
            scheme takes ``https`` when ``USE_SSL`` is set and ``http``
            otherwise. A host without a port takes port 9200.

    Raises:
        ConfigurationError: A host is not a URL with a scheme, a host name and
            a numeric port.
    """

    database_type = "elasticsearch"
    database_model_class = ElasticsearchModel

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        return DatabaseCapabilities.DOCUMENT_STORE | DatabaseCapabilities.BOUNDED_DELETE

    def __init__(
        self, name: str, domain: "Domain", config: TypingMapping[str, _Any]
    ) -> None:
        self.name = name
        self.domain = domain
        self.config = config

        database_uri = config["database_uri"]
        if isinstance(database_uri, str):
            database_uri = json.loads(database_uri)

        self._database_model_classes: dict[str, type[_Any]] = {}

        # The client needs each host as a full ``scheme://host:port`` URL and
        # takes no ``use_ssl`` flag. ``_normalize_host`` turns ``localhost``,
        # ``localhost:9200`` and ``http://es`` into full URLs.
        use_ssl = self.config.get("USE_SSL", False)
        scheme = "https" if use_ssl else "http"
        hosts = [
            _normalize_host(host, scheme) if isinstance(host, str) else host
            for host in database_uri["hosts"]
        ]
        # The client checks each host URL at construction. For a URL it cannot
        # parse, its message repeats the URL with the credentials. The error
        # leaves out that message and the exception chain.
        try:
            self._client = Elasticsearch(
                hosts,
                verify_certs=self.config.get("VERIFY_CERTS", False),
            )
        except ValueError:
            raise ConfigurationError(
                "Invalid Elasticsearch connection configuration: each host must "
                "be a URL with a scheme, a host name and a numeric port"
            ) from None

    def namespaced_schema_name(self, schema_name: str) -> str:
        """Return ``schema_name`` after the ``NAMESPACE_PREFIX`` config value, if set.

        The ``NAMESPACE_SEPARATOR`` config value joins the two, ``_`` by default.
        """
        if self.config.get("NAMESPACE_PREFIX"):
            separator = "_"
            if self.config.get("NAMESPACE_SEPARATOR"):
                separator = self.config["NAMESPACE_SEPARATOR"]

            schema_name = f"{self.config['NAMESPACE_PREFIX']}{separator}{schema_name}"

        return schema_name

    @staticmethod
    def _set_subfield_names(
        model_cls: type[ElasticsearchModel], custom_attrs: TypingMapping[str, _Any]
    ) -> None:
        """Record which stored names of ``model_cls`` hold text with a sub-field.

        The keyword fields are the ``Text`` fields of a custom model and the
        string attributes Protean maps as ``text`` with a ``wildcard``
        sub-field. The text item fields are the list and set attributes with
        that mapping. A custom model maps the fields in ``custom_attrs`` itself.
        """
        derived = {
            stored_name: name.field
            for stored_name, name in query_names(model_cls).by_stored.items()
            if stored_name not in custom_attrs
        }
        custom_text = {
            stored_name
            for stored_name, value in custom_attrs.items()
            if isinstance(value, elasticsearch_dsl.Text)
        }
        model_cls._wildcard_fields = {
            stored_name
            for stored_name, field_obj in derived.items()
            if _needs_wildcard_subfield(field_obj)
        }
        model_cls._keyword_fields = custom_text | model_cls._wildcard_fields
        model_cls._text_item_fields = {
            stored_name
            for stored_name, field_obj in derived.items()
            if _holds_text_items(field_obj)
        }

    @override
    def get_session(self) -> "ESSession":
        return ESSession(self)

    @override
    def new_session(self) -> "ESSession":
        return ESSession(self)

    @override
    def commit(self, session: SessionProtocol) -> None:
        """Do nothing: every Elasticsearch write is final when it returns."""

    @override
    def rollback(self, session: SessionProtocol) -> None:
        """Do nothing: Elasticsearch cannot undo a write."""

    @override
    def get_connection(self) -> Elasticsearch:
        return self._client

    @override
    def ping(self) -> bool:
        return bool(self._client.ping())

    @override
    def health(self) -> DatabaseHealth:
        """Return a health record with no pool, because the client reports no pool counters."""
        return DatabaseHealth(pool=None)

    @override
    def dao_for(self, entity_cls: _Any, model_cls: _Any) -> "ElasticsearchDAO":
        return ElasticsearchDAO(self, entity_cls, model_cls)

    @override
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[BaseDatabaseModel] | None = None,
    ) -> type[DatabaseModelPort]:
        if model_cls is None:
            return self._build_model(entity_cls)
        return self._decorate_model(entity_cls, model_cls)

    def _decorate_model(
        self, entity_cls: _Any, database_model_cls: type[_Any]
    ) -> type[_Any]:
        schema_name = self.namespaced_schema_name(
            database_model_cls.derive_schema_name()
        )
        cache_key = _fully_qualified_name(entity_cls)

        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        if issubclass(database_model_cls, ElasticsearchModel):
            if database_model_cls._index._name is None:
                # A subclass with no inner ``Index`` shares its base's unnamed
                # index, and a search on an unnamed index reads every index.
                options = _custom_index_options(schema_name, self.config)
                index = Index(name=options["name"])
                index.settings(**options.get("settings", {}))
                index.document(database_model_cls)
                database_model_cls._index = index
            return database_model_cls
        else:
            custom_attrs = {
                key: value
                for (key, value) in vars(database_model_cls).items()
                if key not in ["Meta", "__module__", "__doc__", "__weakref__"]
            }

            options = _custom_index_options(schema_name, self.config)

            index_cls = type("Index", (object,), options)

            custom_attrs.update({"Index": index_cls, FRAMEWORK_BUILT: True})

            # The ``Document`` metaclass removes the field entries from the dict
            # that ``type()`` receives.
            custom_attrs_snapshot = dict(custom_attrs)

            # The type checker sees the result of ``type()`` as a bare ``type``.
            decorated_database_database_model_cls = typing.cast(
                "type[ElasticsearchModel]",
                type(
                    database_model_cls.__name__,
                    (ElasticsearchModel, database_model_cls),
                    custom_attrs,
                ),
            )

            decorated_database_database_model_cls._index.mapping(
                _derived_mapping(
                    decorated_database_database_model_cls, custom_attrs_snapshot
                )
            )
            self._set_subfield_names(
                decorated_database_database_model_cls, custom_attrs_snapshot
            )

            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: _Any) -> type[_Any]:
        """Build the model class for ``entity_cls`` from its fields, or return the cached one."""
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)
        schema_name = self.namespaced_schema_name(entity_cls.meta_.schema_name)

        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            meta_ = Options()
            meta_.part_of = entity_cls

            options = {}
            options["name"] = schema_name
            if self.config.get("SETTINGS"):
                options["settings"] = self.config["SETTINGS"]

            index_cls = type("Index", (object,), options)

            attrs = {"meta_": meta_, "Index": index_cls, FRAMEWORK_BUILT: True}

            # The type checker sees the result of ``type()`` as a bare ``type``.
            database_model_cls = typing.cast(
                "type[ElasticsearchModel]",
                type(entity_cls.__name__ + "Model", (ElasticsearchModel,), attrs),
            )

            database_model_cls._index.mapping(_derived_mapping(database_model_cls, {}))
            self._set_subfield_names(database_model_cls, {})

            self._database_model_classes[cache_key] = database_model_cls

        return database_model_cls

    def _owned_element_classes(self) -> list[type]:
        """Return every aggregate, entity and projection this provider owns.

        Reads the registry's raw element map, so Protean's internal aggregates
        (the per-provider outbox and ``processed_message``) are included.
        Abstract elements are left out: they are base classes and have no index.
        """
        elements = self.domain.registry._elements
        return [
            record.cls
            for element_type in ("AGGREGATE", "ENTITY", "PROJECTION")
            for record in elements.get(element_type, {}).values()
            if not record.cls.meta_.abstract
            and owns(self.domain, self.name, record.cls)
        ]

    @override
    def clear(self) -> None:
        """Delete every document from the provider's indices, and keep the indices."""
        conn = self.get_connection()

        for cls in self._owned_element_classes():
            repo = self.domain.repository_for(cls)
            database_model_cls = _index_model(repo._database_model)
            if conn.indices.exists(index=database_model_cls._index._name):
                conn.delete_by_query(
                    refresh=True,
                    index=database_model_cls._index._name,
                    body={"query": {"match_all": {}}},
                )

        if current_uow and current_uow.in_progress:
            current_uow.rollback()

    @override
    def close(self) -> None:
        if hasattr(self, "_client") and self._client:
            self._client.close()

    @override
    def create_schema(self) -> None:
        """Create each missing index, with its mapping."""
        conn = self.get_connection()

        for cls in self._owned_element_classes():
            database_model_cls = _index_model(
                self.domain.repository_for(cls)._database_model
            )
            if not database_model_cls._index.exists(using=conn):
                database_model_cls.init(using=conn)

    @override
    def drop_schema(self) -> None:
        """Delete each index the provider owns."""
        conn = self.get_connection()

        for cls in self._owned_element_classes():
            database_model_cls = _index_model(
                self.domain.repository_for(cls)._database_model
            )
            if database_model_cls._index.exists(using=conn):
                conn.indices.delete(index=database_model_cls._index._name)


class DefaultLookup(LookupPort):
    """Base class for the Elasticsearch lookups.

    Args:
        source: The field name the query compares.
        target: The value the field is compared with.
        database_model_cls: The model class, whose ``_keyword_fields`` names
            the fields whose queries read the ``.keyword`` sub-field.
    """

    def __init__(
        self,
        source: _Any,
        target: _Any,
        *,
        database_model_cls: type[DatabaseModelPort] | None = None,
    ) -> None:
        self.source, self.target = source, target
        self.database_model_cls = database_model_cls

    def as_expression(self) -> _Any:
        """Return the Elasticsearch query for this comparison."""
        raise NotImplementedError

    def process_source(self) -> _Any:
        """Return the field name the query compares."""
        return self.source

    def process_target(self) -> _Any:
        """Return the target in the form a document holds it.

        A ``UUID`` becomes a string, a ``time`` its ISO 8601 text, a
        ``timedelta`` its whole number of microseconds and a ``Decimal`` its
        exact text.

        Raises:
            NotImplementedError: The target is an :class:`~protean.utils.query.F`
                expression. A column-to-column comparison needs a Painless
                ``script`` query, which this adapter does not build.
        """
        if isinstance(self.target, F):
            target_name = _shown_name(self.database_model_cls, self.target.name)
            raise NotImplementedError(
                f"Column-to-column comparison via F({target_name!r}) is not "
                "supported on the Elasticsearch adapter. This lookup needs a "
                "Painless script query, which is not implemented. Use a backend "
                "that supports column-to-column comparison (the in-memory or "
                "SQLAlchemy adapter), or express the predicate without F()."
            )
        if isinstance(self.target, UUID):
            self.target = str(self.target)
        self.target = _es_stored_value(self.target)

        return self.target

    def should_use_keyword_field(self, field_name: str) -> bool:
        """Return whether queries on ``field_name`` read its ``.keyword`` sub-field."""
        keyword_fields = getattr(self.database_model_cls, "_keyword_fields", None)
        if keyword_fields is not None:
            return field_name in keyword_fields

        # A lookup with no model class, or a model class with no
        # ``_keyword_fields``, reads the field itself.
        return False

    def _query_field(self) -> str:
        """Return the field the query reads: the ``.keyword`` sub-field of a text field, or the field."""
        field_name: str = self.process_source()
        if not field_name.endswith(".keyword") and self.should_use_keyword_field(
            field_name
        ):
            return f"{field_name}.keyword"
        return field_name

    def _source_field(self) -> _Any:
        """Return the entity field the query compares, or ``None`` when it is unknown."""
        source: str = self.process_source()
        return _stored_field(self.database_model_cls, source.removesuffix(".keyword"))

    def _reads_decimal_items(self) -> bool:
        """Return whether the query compares the items of a list or set of ``Decimal``."""
        field_obj = self._source_field()
        return (
            is_list_or_set_field(field_obj)
            and _held_value_type(field_obj) is decimal.Decimal
        )

    def _decimal_items_query(self, texts: list[_Any]) -> _Any:
        """Return a query that matches documents whose list field holds one of ``texts``.

        A field the model declares as analyzed text matches on its ``.keyword``
        sub-field alone, and matches nothing without one.
        """
        field_name: str = self.process_source().removesuffix(".keyword")
        model_cls: _Any = self.database_model_cls
        declared = model_cls._index.resolve_field(field_name)
        if getattr(declared, "name", None) in _ANALYZED_TEXT_TYPES:
            # The analyzer drops a minus sign, so the field itself matches
            # ``3.1`` for a stored ``-3.1``.
            return query.Q("terms", **{f"{field_name}.keyword": texts})
        return _decimal_items_query(field_name, texts)

    def _reads_wildcard_subfield(self, field_name: str) -> bool:
        """Return whether ``field_name`` is the ``wildcard`` sub-field of a string field Protean built."""
        base_name = field_name.removesuffix(".keyword")
        return base_name != field_name and base_name in getattr(
            self.database_model_cls, "_wildcard_fields", ()
        )


# The Elasticsearch types whose analyzer changes the text a query compares.
_ANALYZED_TEXT_TYPES = frozenset({"text", "match_only_text", "search_as_you_type"})


def _decimal_items_query(field_name: str, texts: list[_Any]) -> _Any:
    """Return a query that matches documents whose list ``field_name`` holds one of ``texts``.

    Elasticsearch maps the items by the first document it indexes. Text items
    map to ``text``, whose analyzer drops a minus sign, so the query reads the
    ``keyword`` sub-field. An index first written with JSON numbers maps them to
    ``float`` with no sub-field, so the query reads the field itself. A text over
    the ``ignore_above`` limit of the sub-field matches nothing.
    """
    keyword_name = f"{field_name}.keyword"
    return query.Q(
        "bool",
        should=[
            query.Q("terms", **{keyword_name: texts}),
            query.Q(
                "bool",
                filter=[query.Q("terms", **{field_name: texts})],
                must_not=[
                    query.Q("exists", field=keyword_name),
                    # The analyzer splits a text the sub-field ignored for its
                    # length, and a part of it can equal a target.
                    query.Q("term", _ignored=keyword_name),
                ],
            ),
        ],
        minimum_should_match=1,
    )


def _empty_string_query(field_name: str) -> _Any:
    """Return a query that matches documents whose ``field_name`` holds ``""``."""
    # A ``term`` query for ``""`` matches nothing on a ``wildcard`` field.
    return query.Q(
        "bool",
        filter=[query.Q("exists", field=field_name)],
        must_not=[query.Q("regexp", **{field_name: ".+"})],
    )


def _text_item_query(field_name: str, item: _Any) -> _Any:
    """Return a query that matches documents whose list ``field_name`` holds ``item``."""
    if item == "":
        # A ``term`` query for ``""`` matches nothing on a ``wildcard`` field.
        # ``_empty_string_query`` misses a list that also holds other items.
        return query.Q("regexp", **{field_name: "()"})
    return query.Q("term", **{field_name: item})


@ESDatabase.register_lookup
class Exact(DefaultLookup):
    """A ``term`` query for an exact match."""

    lookup_name = "exact"

    @override
    def as_expression(self) -> _Any:
        # Only the ``.keyword`` subfield of a text field matches exactly.
        field_name = self._query_field()
        target_value = self.process_target()
        if target_value == "" and self._reads_wildcard_subfield(field_name):
            return _empty_string_query(field_name)

        return query.Q("term", **{field_name: target_value})


@ESDatabase.register_lookup
class IExact(DefaultLookup):
    """A ``term`` query for a case-insensitive exact match."""

    lookup_name = "iexact"

    @override
    def as_expression(self) -> _Any:
        field_name = self._query_field()
        target_value = self.process_target()
        if target_value == "" and self._reads_wildcard_subfield(field_name):
            return _empty_string_query(field_name)

        # ``case_insensitive`` works on ``keyword`` and ``wildcard`` fields.
        return query.Q(
            "term",
            **{field_name: {"value": target_value, "case_insensitive": True}},
        )


@ESDatabase.register_lookup
class In(DefaultLookup):
    """A ``terms`` query for a value in a list or tuple."""

    lookup_name = "in"

    @override
    def process_target(self) -> _Any:
        assert isinstance(self.target, (list, tuple))
        return super().process_target()

    @override
    def as_expression(self) -> _Any:
        # Only the ``.keyword`` subfield of a text field matches exactly.
        field_name = self._query_field()
        values = list(self.process_target())
        if "" in values and self._reads_wildcard_subfield(field_name):
            others = [value for value in values if value != ""]
            return query.Q(
                "bool",
                should=[
                    query.Q("terms", **{field_name: others}),
                    _empty_string_query(field_name),
                ],
                minimum_should_match=1,
            )

        return query.Q("terms", **{field_name: values})


@ESDatabase.register_lookup
class Any(In):
    """A ``terms`` query for a field that holds any of the given values.

    An Elasticsearch field holds many values natively. The query is the one
    :class:`In` builds, except on a list or set of ``Decimal``. A scalar target
    becomes a one-element list.
    """

    lookup_name = "any"

    @override
    def process_target(self) -> _Any:
        if not isinstance(self.target, (list, tuple)):
            # The call skips the list check of ``In`` for a scalar. Pyright
            # cannot check ``self`` here, because this class shadows
            # ``typing.Any``.
            self.target = [
                DefaultLookup.process_target(self)  # pyright: ignore[reportArgumentType]
            ]
            return self.target
        return super().process_target()

    @override
    def as_expression(self) -> _Any:
        if self._reads_decimal_items():
            return self._decimal_items_query(self.process_target())
        return super().as_expression()


@ESDatabase.register_lookup
class Overlap(Any):
    """The query :class:`Any` builds, for a field that shares a value with the given list."""

    lookup_name = "overlap"


class _RangeLookup(DefaultLookup):
    """Base class for the lookups whose name is an operator of the ``range`` query."""

    @override
    def as_expression(self) -> _Any:
        """Return the ``range`` query for the target.

        Raises:
            IncorrectUsageError: The field holds a ``Decimal`` that the model
                maps to no numeric type.
        """
        _refuse_decimal_text_order(self.database_model_cls, self.process_source())
        return query.Q(
            "range",
            **{self._query_field(): {self.lookup_name: self.process_target()}},
        )


@ESDatabase.register_lookup
class GreaterThan(_RangeLookup):
    """A ``range`` query for values above the target."""

    lookup_name = "gt"


@ESDatabase.register_lookup
class GreaterThanOrEqual(_RangeLookup):
    """A ``range`` query for values at or above the target."""

    lookup_name = "gte"


@ESDatabase.register_lookup
class LessThan(_RangeLookup):
    """A ``range`` query for values below the target."""

    lookup_name = "lt"


@ESDatabase.register_lookup
class LessThanOrEqual(_RangeLookup):
    """A ``range`` query for values at or below the target."""

    lookup_name = "lte"


@ESDatabase.register_lookup
class Contains(DefaultLookup):
    """A case-sensitive ``wildcard`` query for values that contain the target.

    On a list or set field the target is a list, and the query has one
    filter per item, so it matches a document whose field holds every item.

    Raises:
        IncorrectUsageError: The target on a list or set field is not a list
            or a tuple.
    """

    lookup_name = "contains"

    @override
    def as_expression(self) -> _Any:
        field_name = self._query_field()
        if is_list_or_set_field(self._source_field()):
            # Only ``contains`` matches ``str`` items on the ``.keyword``
            # sub-field. On a list of ``str``, other lookups and sorts read the
            # field itself.
            reads_text_items = field_name in getattr(
                self.database_model_cls, "_text_item_fields", ()
            )
            if reads_text_items:
                field_name = f"{field_name}.keyword"
            items = self.process_target()
            if not isinstance(items, list):
                # A scalar would be split into its characters.
                source_name = _shown_name(self.database_model_cls, self.source)
                raise IncorrectUsageError(
                    f"`contains` on `{source_name}` takes a list, not {items!r}."
                )
            if self._reads_decimal_items():
                return query.Q(
                    "bool",
                    filter=[self._decimal_items_query([item]) for item in items],
                )
            forms = [json_form(item) for item in items]
            if reads_text_items:
                filters = [_text_item_query(field_name, form) for form in forms]
            else:
                filters = [query.Q("term", **{field_name: form}) for form in forms]
            return query.Q("bool", filter=filters)

        # A ``wildcard`` query matches case-sensitively on a keyword field.

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"*{self.process_target()}*"}},
        )


@ESDatabase.register_lookup
class IContains(DefaultLookup):
    """A case-insensitive ``wildcard`` query for values that contain the target."""

    lookup_name = "icontains"

    @override
    def as_expression(self) -> _Any:
        return query.Q(
            "wildcard",
            **{
                self._query_field(): {
                    "value": f"*{self.process_target()}*",
                    "case_insensitive": True,
                }
            },
        )


@ESDatabase.register_lookup
class Startswith(DefaultLookup):
    """A ``wildcard`` query for values that start with the target."""

    lookup_name = "startswith"

    @override
    def as_expression(self) -> _Any:
        # ``wildcard`` queries work on keyword fields.
        field_name = self._query_field()

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"{self.process_target()}*"}},
        )


@ESDatabase.register_lookup
class Endswith(DefaultLookup):
    """A ``wildcard`` query for values that end with the target."""

    lookup_name = "endswith"

    @override
    def as_expression(self) -> _Any:
        # ``wildcard`` queries work on keyword fields.
        field_name = self._query_field()

        return query.Q(
            "wildcard",
            **{field_name: {"value": f"*{self.process_target()}"}},
        )


@ESDatabase.register_lookup
class IsNull(DefaultLookup):
    """An ``exists`` query for a missing or present field.

    ``Q(field__isnull=False)`` matches the documents that hold ``field``, and
    ``Q(field__isnull=True)`` matches the rest.
    """

    lookup_name = "isnull"

    @override
    def as_expression(self) -> _Any:
        exists = query.Q("exists", field=self.process_source())
        return ~exists if self.target else exists


def register() -> None:
    """Register the Elasticsearch provider when ``elasticsearch`` is installed."""
    try:
        import elasticsearch  # noqa: F401, PLC0415

        databases.register(
            "elasticsearch",
            "protean.adapters.database.elasticsearch.ESDatabase",
        )
        logger.debug("Elasticsearch provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"Elasticsearch provider not registered: "
            f"elasticsearch package not available ({e})"
        )


_PORT_CHECK: type[DatabasePort] = ESDatabase
_MODEL_PORT_CHECK: type[DatabaseModelPort] = ElasticsearchModel
_DAO_PORT_CHECK: type[DAOPort] = ElasticsearchDAO
