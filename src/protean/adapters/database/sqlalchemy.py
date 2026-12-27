"""SQLAlchemy database providers, DAO, column types and lookups."""

import contextlib
import copy
import decimal
import functools
import hashlib
import importlib
import json
import logging
import operator
import pathlib
import re
import threading
import time
import types
import typing
import uuid
import weakref
from abc import abstractmethod
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import UTC
from datetime import date as _date
from datetime import datetime as _datetime
from datetime import time as _time
from datetime import timedelta as _timedelta
from enum import Enum
from typing import TYPE_CHECKING, ClassVar, override

import sqlalchemy.dialects.postgresql as psql
from sqlalchemy import (
    DDL,
    Column,
    Computed,
    MetaData,
    Row,
    Table,
    and_,
    case,
    create_engine,
    delete,
    event,
    func,
    inspect,
    literal,
    literal_column,
    or_,
    orm,
    select,
    text,
    true,
    type_coerce,
    update,
)
from sqlalchemy import (
    Index as SAIndex,
)
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import mssql, mysql
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.dialects.mysql import mariadb as mariadb_dialect
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.engine.url import URL, make_url
from sqlalchemy.exc import ArgumentError, CompileError, DatabaseError, IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.pool import QueuePool
from sqlalchemy.schema import CreateIndex
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import ClauseElement, Grouping
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.sql.schema import NULL_UNSPECIFIED
from sqlalchemy.types import CHAR, TypeDecorator

from protean.core.database_model import (
    BaseDatabaseModel,
    declared_attribute_names,
    digest_column_name,
    string_renames,
    unique_value_object_fields,
    value_object_digest,
)
from protean.core.index import RENDERED_INDEX_DIALECTS, RawIndex
from protean.core.index import Index as ProteanIndex
from protean.core.queryset import ResultSet
from protean.core.value_object import BaseValueObject
from protean.exceptions import (
    ConfigurationError,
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
    stored_columns,
)
from protean.fields.resolved import (
    ResolvedField,
    enum_value_type,
    generated_uuid_text_length,
    holds_json_items,
    is_free_form_list,
    is_free_form_list_type,
    is_list_or_set_field,
    json_form,
    literal_value_type,
)
from protean.fields.spec import _UNSET, FieldSpec, holds_decimal
from protean.fields.unique_value import DIGEST_LENGTH, unique_text
from protean.infra.dao_write import _unique_key_criteria
from protean.infra.database import owns
from protean.infra.name_translation import QueryName, QueryNames, query_names
from protean.infra.registry import databases
from protean.port.dao import (
    BoundedDeletePort,
    ClaimCandidatesPort,
    DAOPort,
    HoldBack,
    InsertIfAbsentPort,
    LookupPort,
    NativeClaimPort,
    RawQueryDAOPort,
)
from protean.port.database import (
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
    SchemaMigrationDatabasePort,
    SchemaMigrator,
    SessionProtocol,
)
from protean.port.health import PoolStats
from protean.utils import (
    IdentityStrategy,
    IdentityType,
    _fully_qualified_name,
    ensure_utc_aware,
    occ_trace,
)
from protean.utils.class_form import FRAMEWORK_BUILT
from protean.utils.container import Options
from protean.utils.globals import _domain_context_stack, current_domain, current_uow
from protean.utils.logging import get_logging_config_value
from protean.utils.query import F, Q, RegisterLookupMixin, split_lookup_key
from protean.utils.reflection import attributes, declared_fields, id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain

logging.getLogger("sqlalchemy").setLevel(logging.ERROR)

logger = logging.getLogger(__name__)

# The slow-query logger is separate so operators can route its WARNINGs
# independently from other repository errors.
slow_query_logger = logging.getLogger(__name__ + ".slow_query")
query_logger = logging.getLogger(__name__ + ".query")

# A DBAPI connection runs one cursor at a time, so ``conn.info`` holds one
# start time per connection.
_QUERY_START_KEY = "protean_query_start_time"


def _order_keys(order_by: str | Sequence[str] | None) -> list[str]:
    if not order_by:
        return []
    return [order_by] if isinstance(order_by, str) else list(order_by)


def _null_aware_sort_key(stored: str, row: typing.Any) -> tuple[bool, typing.Any]:
    """Return a sort key that ranks ``None`` above every value, as PostgreSQL does.

    ``stored`` is the name of the column of ``row`` to sort by.
    """
    value = row._mapping[stored]
    return (value is None, value)


def _truncate_statement(statement: str, max_chars: int) -> str:
    if max_chars <= 0 or len(statement) <= max_chars:
        return statement
    return statement[:max_chars] + "..."


def _maybe_log_query(
    statement: str, parameters: typing.Any, duration_ms: float
) -> None:
    """Log a query at DEBUG, or at WARNING when it exceeds the slow-query threshold.

    The records go through stdlib loggers, so the correlation filter on the root
    logger's handlers adds ``correlation_id`` and ``causation_id``. The shared
    redaction filter redacts ``parameters``, so they pass through unchanged here.
    """
    try:
        threshold_ms = float(get_logging_config_value("slow_query_threshold_ms", 100))
    except (TypeError, ValueError):
        threshold_ms = 100.0

    is_slow = duration_ms > threshold_ms

    # Production runs mostly take this branch, so it returns before truncation.
    if not is_slow and not query_logger.isEnabledFor(logging.DEBUG):
        return

    try:
        truncate_chars = int(get_logging_config_value("slow_query_truncate_chars", 500))
    except (TypeError, ValueError):
        truncate_chars = 500
    extra = {
        "statement": _truncate_statement(statement, truncate_chars),
        "duration_ms": duration_ms,
        "parameters": parameters,
        "threshold_ms": threshold_ms,
    }
    if is_slow:
        slow_query_logger.warning("repository.sqlalchemy.slow_query", extra=extra)
    else:
        query_logger.debug("repository.sqlalchemy.query", extra=extra)


def _install_query_timing(engine: typing.Any) -> None:
    """Attach listeners to ``engine`` that time and log each query."""

    @event.listens_for(engine, "before_cursor_execute")
    def _before(
        conn: typing.Any,
        cursor: typing.Any,
        statement: str,
        parameters: typing.Any,
        context: typing.Any,
        executemany: bool,
    ) -> None:
        conn.info[_QUERY_START_KEY] = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def _after(
        conn: typing.Any,
        cursor: typing.Any,
        statement: str,
        parameters: typing.Any,
        context: typing.Any,
        executemany: bool,
    ) -> None:
        start = conn.info.pop(_QUERY_START_KEY, None)
        if start is None:
            return
        duration_ms = (time.perf_counter() - start) * 1000
        try:
            _maybe_log_query(statement, parameters, duration_ms)
        except Exception:
            logger.debug("slow_query_log_emission_failed", exc_info=True)


class GUID(TypeDecorator[uuid.UUID]):
    """A UUID column: native on PostgreSQL and MSSQL, hex ``CHAR(32)`` elsewhere."""

    impl = CHAR
    cache_ok = True

    @override
    def load_dialect_impl(self, dialect: typing.Any) -> typing.Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(psql.UUID())
        elif dialect.name == "mssql":
            return dialect.type_descriptor(mssql.UNIQUEIDENTIFIER())
        else:
            return dialect.type_descriptor(CHAR(32))

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if value is None:
            return value
        elif dialect.name == "postgresql":
            return str(value)
        elif dialect.name == "mssql":
            return value if isinstance(value, uuid.UUID) else uuid.UUID(value)
        else:
            if not isinstance(value, uuid.UUID):
                return f"{uuid.UUID(value).int:032x}"
            else:
                return f"{value.int:032x}"

    @override
    def process_result_value(
        self, value: typing.Any, dialect: typing.Any
    ) -> typing.Any:
        if value is None:
            return value
        else:
            if not isinstance(value, uuid.UUID):
                value = uuid.UUID(value)
            return value


def _wrapping_type_repr(type_: TypeDecorator[typing.Any]) -> str:
    """Return a repr of ``type_`` that rebuilds it with its wrapped type.

    The default repr lists the wrapped type's arguments, such as
    ``UTCDateTime(fsp=6)``, which the wrapping type's ``__init__`` does not
    accept. Schema tools such as Alembic autogenerate render a column type from
    its repr, and qualify only the outer name. The wrapped type is qualified
    here through ``sa``, the name an Alembic migration imports SQLAlchemy as.
    """
    module = type(type_.impl).__module__
    if module.startswith("sqlalchemy.dialects."):
        prefix = "sa.dialects." + module.split(".")[2] + "."
    else:
        prefix = "sa."
    return f"{type(type_).__name__}({prefix}{type_.impl!r})"


class UTCDateTime(TypeDecorator[_datetime]):
    """A datetime column that holds UTC on a database with no offset storage.

    A bound value, whether written or compared in a filter, is converted to UTC
    and stored without an offset. A naive value is read as UTC. A loaded value
    is returned UTC-aware.

    Args:
        impl: The dialect's datetime type to wrap, so the column DDL is
            unchanged. Defaults to a plain ``DateTime``.
    """

    impl: sa_types.TypeEngine[typing.Any] | type[sa_types.TypeEngine[typing.Any]] = (
        sa_types.DateTime
    )
    cache_ok = True

    def __init__(self, impl: sa_types.DateTime | None = None) -> None:
        super().__init__()
        self.impl = impl if impl is not None else sa_types.DateTime()

    @override
    def __repr__(self) -> str:
        return _wrapping_type_repr(self)

    @override
    def coerce_compared_value(self, op: typing.Any, value: typing.Any) -> typing.Any:
        # A TypeDecorator binds every operand with itself by default, so a
        # string in ``startswith`` would reach the datetime bind processor,
        # which rejects it. Only a datetime operand needs the UTC conversion.
        # SQLAlchemy types an ``in`` list from its first value, so a leading
        # None must keep this type for the datetimes after it.
        if value is None or isinstance(value, _datetime):
            return self
        return self.impl_instance.coerce_compared_value(op, value)

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if isinstance(value, _datetime):
            return ensure_utc_aware(value).astimezone(UTC).replace(tzinfo=None)
        return value

    @override
    def process_result_value(
        self, value: typing.Any, dialect: typing.Any
    ) -> typing.Any:
        if isinstance(value, _datetime):
            return ensure_utc_aware(value).astimezone(UTC)
        return value


# Dialects whose datetime column stores no UTC offset, so a ``DateTime`` field
# is mapped to ``UTCDateTime`` there. PostgreSQL's ``timestamp without time
# zone`` would otherwise store an aware value in the session's time zone.
_UTC_DATETIME_DIALECTS = frozenset(
    {"sqlite", "mysql", "mariadb", "mssql", "postgresql"}
)


def _with_utc_storage(
    column_type: typing.Any, *, dialect_name: str, resolved_type: type | None
) -> typing.Any:
    """Wrap a ``DateTime`` field's column type in ``UTCDateTime`` where needed.

    Returns ``column_type`` unchanged on any other dialect and for any other field.
    """
    if (
        dialect_name in _UTC_DATETIME_DIALECTS
        and resolved_type is _datetime
        and isinstance(column_type, sa_types.DateTime)
    ):
        return UTCDateTime(column_type)
    return column_type


class _StoredInterval(sa_types.Interval):
    """An ``Interval`` stored in a given datetime type where no native type exists.

    SQLAlchemy emulates an interval as an offset from the epoch in a plain
    ``DateTime``. That type loses microseconds on MySQL, which rounds them, and
    on MariaDB, which truncates them. SQL Server rounds the offset to about
    3 ms.

    Args:
        impl: The dialect's datetime type that stores the offset.
    """

    cache_ok = True

    def __init__(self, impl: sa_types.DateTime) -> None:
        super().__init__()
        # ``Interval`` declares ``impl`` as the ``DateTime`` class. A
        # ``TypeDecorator`` also accepts an instance there.
        self.impl = impl  # type: ignore[assignment]

    @override
    def __repr__(self) -> str:
        return _wrapping_type_repr(self)


# The collation that orders the text of a SQLite ``Decimal`` column by number.
# Table definitions store this name, so a rename breaks existing databases.
DECIMAL_COLLATION = "protean_decimal"


def _decimal_sort_key(value: str) -> tuple[int, decimal.Decimal | str]:
    """Return the sort key of a stored decimal, with any other text after the numbers."""
    try:
        number = decimal.Decimal(value)
    except decimal.InvalidOperation:
        return 1, value
    # A comparison with a NaN raises, and an infinity is no stored number.
    return (0, number) if number.is_finite() else (1, value)


def _compare_decimal_text(left: str, right: str) -> int:
    """Return -1, 0 or 1 as ``left`` sorts before, with or after ``right``."""
    left_key, right_key = _decimal_sort_key(left), _decimal_sort_key(right)
    if left_key == right_key:
        return 0
    # The first items decide between a number and a text, so the second items
    # are compared only when both have one type.
    return -1 if left_key < right_key else 1


def _exact_decimal(value: typing.Any) -> decimal.Decimal:
    """Return ``value`` as a ``Decimal``, a float by the shortest text that names it."""
    # ``Decimal(0.1)`` holds the binary value of the float in full.
    return decimal.Decimal(str(value) if isinstance(value, float) else value)


def decimal_column_text(value: typing.Any) -> typing.Any:
    """Return the text that a SQLite ``Decimal`` column holds for a stored number.

    Returns a value that is no number unchanged.
    """
    return str(_exact_decimal(value)) if isinstance(value, (int, float)) else value


_ARITHMETIC_OPERATORS = frozenset(
    {
        operator.add,
        operator.sub,
        operator.mul,
        operator.truediv,
        operator.floordiv,
        operator.mod,
        operator.neg,
    }
)


class _DecimalText(TypeDecorator[decimal.Decimal]):
    """A ``Decimal`` column stored as exact text that compares by number.

    SQLite stores a number with a fraction as a float, which holds about 15
    digits. The column uses the ``DECIMAL_COLLATION`` collation, so each
    connection that sorts or compares it must register that collation.
    A number loaded from an older ``NUMERIC`` column becomes a ``Decimal`` too.
    Arithmetic on the column gives a ``Numeric``, which SQLite computes as a float.
    Raises ``ValueError`` when a write holds a NaN or an infinity.
    """

    impl = sa_types.String
    cache_ok = True

    class Comparator(
        TypeDecorator.Comparator[typing.Any], sa_types.String.Comparator[typing.Any]
    ):
        """The operators of the column, with ``+`` as addition."""

        __slots__ = ()

        @override
        def operate(
            self, op: typing.Any, *other: typing.Any, **kwargs: typing.Any
        ) -> typing.Any:
            # A string type reads ``+`` as concatenation, and compares the result
            # of any other arithmetic as text.
            if op in _ARITHMETIC_OPERATORS:
                return op(type_coerce(self.expr, sa_types.Numeric()), *other)
            return super().operate(op, *other, **kwargs)

        @override
        def reverse_operate(
            self, op: typing.Any, other: typing.Any, **kwargs: typing.Any
        ) -> typing.Any:
            if op in _ARITHMETIC_OPERATORS:
                return op(other, type_coerce(self.expr, sa_types.Numeric()))
            return super().reverse_operate(op, other, **kwargs)

    comparator_factory = Comparator

    def __init__(self) -> None:
        super().__init__(collation=DECIMAL_COLLATION)

    @override
    def coerce_compared_value(self, op: typing.Any, value: typing.Any) -> typing.Any:
        # SQLAlchemy types an ``in`` list from its first value, so one type must
        # bind a text and a number.
        return _DecimalOperand()

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if value is None:
            return None
        number = _exact_decimal(value)
        if not number.is_finite():
            # The field refuses to load such a value.
            raise ValueError(f"A Decimal column holds only finite numbers, not {value}")
        return str(number)

    @override
    def process_result_value(
        self, value: typing.Any, dialect: typing.Any
    ) -> typing.Any:
        return None if value is None else _exact_decimal(value)


class _DecimalOperand(_DecimalText):
    """The value that a condition compares a ``_DecimalText`` column with.

    A text binds as written. An infinity lies beyond every stored number, and a
    NaN matches no row.
    """

    cache_ok = True

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if isinstance(value, str):
            # A lookup such as ``contains`` searches for the text. In a comparison,
            # the collation of the column reads its number.
            return value
        number = None if value is None else _exact_decimal(value)
        if number is None or number.is_nan():
            return None
        if number.is_infinite():
            # A ``NUMERIC`` column reads this text as an infinity, and would sort
            # the text ``Infinity`` after every number.
            return f"{'-' if number.is_signed() else ''}9E+{decimal.MAX_EMAX}"
        return str(number)


class _IntegerIdentity(TypeDecorator[int]):
    """An integer identity column.

    A declared ``Auto`` or ``Identifier`` field holds its value as a string
    even when ``identity_type`` is ``integer``. psycopg 3 binds a ``str`` as
    text, and PostgreSQL has no ``integer = text`` operator, so the value goes
    back to an ``int`` before it is bound.
    """

    impl = sa_types.Integer
    cache_ok = True

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if isinstance(value, str):
            return int(value)
        return value


class MSSQLJSON(TypeDecorator[typing.Any]):
    """A JSON column for MSSQL, stored as ``NVARCHAR`` text.

    A stored value that is not valid JSON loads as the raw string.

    Args:
        length: The column length. ``None`` gives ``NVARCHAR(MAX)``.
    """

    impl = mssql.NVARCHAR
    cache_ok = True

    def __init__(self, length: int | None = None) -> None:
        super().__init__(length=length)

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        if value is None:
            return value
        return _custom_json_dumps(value)

    @override
    def process_result_value(
        self, value: typing.Any, dialect: typing.Any
    ) -> typing.Any:
        if value is None:
            return value
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return value


def _identity_type_column(identity_type: str) -> type[sa_types.TypeEngine[typing.Any]]:
    """Return the column type that stores an identity of ``identity_type``.

    Raises:
        ConfigurationError: ``identity_type`` is not a known identity type.
    """
    if identity_type == IdentityType.INTEGER.value:
        return _IntegerIdentity
    elif identity_type == IdentityType.STRING.value:
        return sa_types.String
    elif identity_type == IdentityType.UUID.value:
        return GUID
    else:
        raise ConfigurationError(f"Unknown Identity Type {identity_type}")


def _get_identity_type() -> type[sa_types.TypeEngine[typing.Any]]:
    """Return the column type for the domain's configured ``identity_type``."""
    return _identity_type_column(current_domain.config["identity_type"])


def _identifier_string_length(field_obj: typing.Any) -> int:
    """Return the length of a string identifier column for ``field_obj``.

    The length is the field's ``max_length``, else 36 when Protean generates
    the value as UUID text, else 255.
    """
    if isinstance(field_obj, ResolvedField):
        if field_obj.max_length is not None:
            return field_obj.max_length
        generated = generated_uuid_text_length(field_obj, current_domain.config)
        if generated is not None:
            return generated
    return _IDENTITY_STRING_LENGTH


def _identifier_column_type(field_obj: ResolvedField) -> typing.Any:
    """Return the column type of an identifier field.

    The implicit ``id``, and an ``Auto`` or ``Identifier`` field, take the
    ``identity_type`` the field sets, or the domain's when it sets none. An
    annotation-driven ``auto`` field and any other identifier take the column
    of their own Python type. A union of several types and a ``Custom`` field
    over ``bytes`` take a string column.
    """
    if not field_obj._annotated_auto and (
        field_obj._auto_generated or field_obj.field_kind in ("auto", "identifier")
    ):
        if field_obj._identity_type:
            return _identity_type_column(field_obj._identity_type)
        return _get_identity_type()
    if _is_multi_type_union(field_obj._python_type):
        return sa_types.String
    python_type = _resolve_python_type(field_obj)
    # ``_IntegerIdentity`` also binds an integer that arrives as a string.
    if python_type is int:
        return _IntegerIdentity
    if python_type is uuid.UUID:
        return GUID
    if python_type is None:
        return sa_types.String
    return _PYTHON_TYPE_TO_SA.get(python_type, sa_types.String)


def _is_multi_type_union(python_type: typing.Any) -> bool:
    """Return whether ``python_type`` is a union of more than one type besides ``None``."""
    if typing.get_origin(python_type) not in (types.UnionType, typing.Union):
        return False
    args = [a for a in typing.get_args(python_type) if a is not type(None)]
    return len(args) > 1


def _link_target_id_field(field_obj: _ReferenceField) -> ResolvedField | None:
    """Return the identifier field of the entity a link column points to.

    Returns ``None`` while the target is still a class name, or when its
    identifier is not a ``ResolvedField``.
    """
    to_cls = field_obj.reference.to_cls
    if isinstance(to_cls, str):
        return None
    target_id = id_field(to_cls)
    return target_id if isinstance(target_id, ResolvedField) else None


def _checked_identity_field(
    element_cls: typing.Any, provider: "SADatabase"
) -> typing.Any:
    """Return the identifier field ``_refuse_unstorable_identity`` checks, or ``None``.

    Returns ``None`` for an abstract element, an element of an event-sourced
    aggregate, an element with no identifier, and an element whose custom
    database model for ``provider`` declares the identity column. A column that
    only renames the identity takes the field's type, so its field is checked.
    """
    meta = element_cls.meta_
    cluster = getattr(meta, "aggregate_cluster", None) or element_cls
    if getattr(meta, "abstract", False) or getattr(
        cluster.meta_, "is_event_sourced", False
    ):
        return None

    id_fld = id_field(element_cls)
    if id_fld is None:
        return None

    # A custom database model that declares the identity column decides its
    # type, so the domain mapping this check reasons about does not apply.
    models = provider.domain._database_models.get(
        _fully_qualified_name(element_cls), {}
    )
    custom_model = models.get(provider.database_type) or models.get(None)
    attribute_name = id_fld.attribute_name or id_fld.field_name
    if (
        custom_model is not None
        and attribute_name is not None
        and _declares_column_type(
            vars(custom_model).get(attribute_name), attribute_name
        )
    ):
        return None

    return id_fld


def _declared_identity_settings(
    element_cls: typing.Any, id_fld: typing.Any
) -> tuple[typing.Any, typing.Any] | None:
    """Return the ``(identity_type, identity_strategy)`` the identifier field sets.

    Either value is ``None`` when the field leaves it to the domain. Returns
    ``None`` when the framework does not generate the identity: the field
    has a default or is neither an ``Identifier`` nor an ``Auto``.
    """
    spec = getattr(element_cls, "__protean_field_meta__", {}).get(id_fld.field_name)
    if spec is not None:
        if (
            spec.field_kind not in ("identifier", "auto")
            or spec.default is not _UNSET
            or spec.default_factory is not None
        ):
            return None
        return (
            getattr(spec, "_identity_type", None),
            getattr(spec, "_identity_strategy", None),
        )
    if getattr(id_fld, "_auto_generated", False):
        return None, None
    return None


def _refuse_unstorable_identity(
    element_cls: typing.Any, provider: "SADatabase"
) -> None:
    """Refuse an identity this SQL provider cannot store.

    Applies to an identifier that ``_generate_identity`` fills in: an ``Auto``,
    an ``Identifier`` with no default, or the implicit ``id``. Its effective
    ``identity_type`` and ``identity_strategy`` are the field's own when set,
    and the domain configuration otherwise. An integer identity under the
    ``uuid`` strategy is refused, because it makes a 128-bit number no SQL
    integer column holds.

    Skipped: abstract elements, the elements of an event-sourced aggregate, and
    an element whose custom database model for this provider declares the
    identity column.

    Raises:
        ConfigurationError: The element would get an identity its column
            cannot hold.
    """
    id_fld = _checked_identity_field(element_cls, provider)
    if id_fld is None:
        return

    declared = _declared_identity_settings(element_cls, id_fld)
    if declared is None:
        return
    identity_type, identity_strategy = declared

    config = provider.domain.config
    identity_type = identity_type or config["identity_type"]
    identity_strategy = identity_strategy or config["identity_strategy"]
    integer = IdentityType.INTEGER.value
    element_type = getattr(element_cls, "element_type", None)
    kind = element_type.value.title() if element_type else "Element"
    owner = (
        f"{kind} `{element_cls.__name__}` "
        f"on provider `{provider.name}` ({provider.database_type})"
    )

    if identity_type == integer and identity_strategy == IdentityStrategy.UUID.value:
        raise ConfigurationError(
            f"{owner} uses an integer identity under the `uuid` identity "
            f"strategy. The `uuid` strategy makes a 128-bit integer, and "
            f"no SQL integer column holds it. Set "
            f'`identity_strategy = "function"` with an '
            f"`identity_function` that returns integers that fit the column, "
            f"so the id is set when the object is created. Or declare the "
            f"identifier as `field(identifier=True, default_factory=...)` with "
            f"a function that returns integers that fit the column."
        )


# ``json_form`` writes these, and their subclasses, without a ``to_dict()``.
_JSON_FORM_TYPES = (
    str,
    int,
    float,
    list,
    tuple,
    set,
    frozenset,
    dict,
    _date,
    _time,
    _timedelta,
    bytes,
    decimal.Decimal,
    Enum,
    uuid.UUID,
    types.NoneType,
)


def _refuse_undigested_types(element_cls: type) -> None:
    """Refuse ``element_cls`` when a unique value object field holds a ``Custom`` class with no JSON form.

    Such a class is outside ``_JSON_FORM_TYPES`` and has neither ``to_dict()``
    nor ``model_dump()``. The check finds the class alone, with type arguments,
    in a union, or as an item type of a collection. It reads the fields of a
    nested value object, and of the value objects that a list or dict field
    holds. It accepts a type that a value with a JSON form can have, such as
    ``Any`` or ``Sequence``.

    Raises:
        IncorrectUsageError: The error names the field and the type.
    """
    for field_name, field_obj in unique_value_object_fields(element_cls).items():
        value_object_cls = embedded_value_object_cls(field_obj)
        found = _type_with_no_json_form(value_object_cls, set())
        if found is not None:
            inner_name, python_type = found
            raise IncorrectUsageError(
                f"`{element_cls.__name__}.{field_name}` is a unique value object, "
                f"and its field `{inner_name}` holds `{python_type.__name__}`, "
                f"which has no `to_dict()`. A SQL database keeps a digest of the "
                f"whole value, so add `to_dict()` to `{python_type.__name__}` or "
                f"remove `unique=True`."
            )


def _type_with_no_json_form(
    value_object_cls: type | None, seen: set[type]
) -> tuple[str, type] | None:
    """Return the path and the type of the first ``Custom`` class in ``value_object_cls`` with no JSON form."""
    if value_object_cls is None or value_object_cls in seen:
        return None
    seen.add(value_object_cls)
    for name, field_obj in declared_fields(value_object_cls).items():
        custom = getattr(field_obj, "field_kind", None) == "custom"
        for python_type in _field_classes(field_obj):
            if issubclass(python_type, BaseValueObject):
                nested = _type_with_no_json_form(python_type, seen)
                if nested is not None:
                    return f"{name}.{nested[0]}", nested[1]
            elif custom and not _has_json_form(python_type):
                return name, python_type
    return None


def _field_classes(field_obj: typing.Any) -> Iterator[type]:
    """Yield the value object class that ``field_obj`` embeds, or each class its annotation names."""
    return _classes_in(
        embedded_value_object_cls(field_obj) or getattr(field_obj, "_python_type", None)
    )


def _classes_in(
    annotation: typing.Any, seen: tuple[typing.TypeAliasType, ...] = ()
) -> Iterator[type]:
    """Yield each class that ``annotation`` names, alone, in a union or as an item of a collection.

    ``Box[int]`` gives ``Box``. A ``NewType`` and a ``type`` statement give the
    classes of the type they name.
    """
    origin = typing.get_origin(annotation)
    if isinstance(annotation, typing.NewType):
        yield from _classes_in(annotation.__supertype__, seen)
    elif isinstance(annotation, typing.TypeAliasType):
        # ``seen`` stops an alias built from itself.
        if annotation not in seen:
            yield from _classes_in(annotation.__value__, (*seen, annotation))
    elif origin is not None:
        yield from _classes_in_alias(origin, typing.get_args(annotation), seen)
    # ``Any`` says nothing about the class of the value.
    elif isinstance(annotation, type) and annotation is not typing.Any:
        yield annotation


def _classes_in_alias(
    origin: typing.Any,
    args: tuple[typing.Any, ...],
    seen: tuple[typing.TypeAliasType, ...],
) -> Iterator[type]:
    """Yield the classes in the subscripted type ``origin[args]``."""
    if origin is typing.Annotated:
        # Protean never applies a Pydantic serializer to a ``Custom`` value.
        args = args[:1]
    elif isinstance(origin, typing.TypeAliasType):
        args = (origin, *args)
    elif isinstance(origin, type) and origin is not types.UnionType:
        yield origin
        # ``to_dict()`` writes the items itself, whatever their class.
        if hasattr(origin, "to_dict") or not _has_json_form(origin):
            return
    for arg in args:
        yield from _classes_in(arg, seen)


def _has_json_form(python_type: type) -> bool:
    return (
        issubclass(python_type, _JSON_FORM_TYPES)
        or hasattr(python_type, "to_dict")
        or hasattr(python_type, "model_dump")
        or _covers_json_form(python_type)
    )


def _covers_json_form(python_type: type) -> bool:
    """Return whether a type with a JSON form is a subclass of ``python_type``, as ``list`` is of ``Sequence``."""
    # ``issubclass()`` raises for a ``Protocol`` that is not runtime-checkable.
    return not getattr(python_type, "_is_protocol", False) and any(
        issubclass(json_type, python_type) for json_type in _JSON_FORM_TYPES
    )


def _default(value: typing.Any) -> typing.Any:
    if isinstance(value, BaseValueObject):
        return value.to_dict()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _custom_json_dumps(value: typing.Any) -> str:
    """Serialize ``value`` to JSON, with each value object as a dict."""
    return json.dumps(value, default=_default)


def _union_column_arm(python_type: typing.Any) -> typing.Any:
    """Return the union arm that picks a field's column type.

    ``str | None`` gives ``str``. A union with more than one arm besides
    ``None``, led by a ``Literal``, gives ``None``. ``Literal["a"] | None``
    gives the ``Literal``. An annotation that is not a union comes back
    unchanged.
    """
    origin = typing.get_origin(python_type)
    if origin is types.UnionType or origin is typing.Union:
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        # A union led by a Literal (Literal[1] | str) can hold values of more
        # than one type, so it gets no column type.
        if len(args) > 1 and typing.get_origin(args[0]) is typing.Literal:
            return None
        if args:
            python_type = args[0]
    return python_type


def _literal_value_type(literal: typing.Any) -> type | None:
    """Return the one mapped type every value of ``literal`` has, or ``None``."""
    value_type = literal_value_type(literal)
    return value_type if value_type in _PYTHON_TYPE_TO_SA else None


def _resolve_python_type(shim: ResolvedField) -> type | None:
    """Return the core Python type of a resolved field.

    A class with a serializer gives the type the serializer returns.
    An Optional or Union annotation gives one arm. ``list[X]`` and ``set[X]``
    give ``list``, because a set is stored as a list, and ``dict[K, V]`` gives
    ``dict``. A field with ``choices`` resolves to a
    ``Literal``. A ``Literal`` whose values share one mapped type gives that
    type. An Enum whose values are all ``str`` or all ``int`` gives that value
    type, because the column holds the member's value. Any other ``Literal``, or
    any other annotation that is not a class, gives ``None``. So does a
    ``Custom`` field over ``bytes``, which keeps a string column.
    """
    python_type = _union_column_arm(shim._stored_type)
    if python_type is None:
        return None
    origin = typing.get_origin(python_type)
    value_type: type | None = (
        _literal_value_type(python_type) if origin is typing.Literal else python_type
    )
    # ``serialize_custom_value`` gives the adapter base64 text for such a field.
    # That text is longer than the value, so the field's ``max_length`` must not
    # size the column, as it would for ``str``.
    if value_type is bytes and shim.field_kind == "custom":
        return None
    if origin is typing.Literal:
        return value_type

    if origin in (list, set) or python_type in (list, set):
        return list
    if origin is dict or python_type is dict:
        return dict

    value_type = enum_value_type(python_type)
    if value_type is not None:
        return value_type
    return python_type if isinstance(python_type, type) else None


_PYTHON_TYPE_TO_SA: dict[type, type] = {
    bool: sa_types.Boolean,
    int: sa_types.Integer,
    float: sa_types.Float,
    decimal.Decimal: sa_types.Numeric,
    str: sa_types.String,
    bytes: sa_types.LargeBinary,
    _datetime: sa_types.DateTime,
    _date: sa_types.Date,
    _time: sa_types.Time,
    _timedelta: sa_types.Interval,
    dict: sa_types.JSON,
    list: sa_types.JSON,
}


# A partial-index predicate is a filter, so it takes only comparison,
# membership and null lookups.
_PARTIAL_INDEX_OPS = {
    "exact": lambda c, v: c == v,
    "in": lambda c, v: c.in_(v),
    "gt": lambda c, v: c > v,
    "gte": lambda c, v: c >= v,
    "lt": lambda c, v: c < v,
    "lte": lambda c, v: c <= v,
    "isnull": lambda c, v: c.is_(None) if v else c.isnot(None),
}

# ``RENDERED_INDEX_DIALECTS`` in ``protean.core.index`` owns the dialect set.
# A dialect added there needs a factory here, and
# ``test_factory_map_covers_every_rendered_dialect`` fails until it has one.
#
# SQLAlchemy declares ``psql.dialect`` and ``mssql.dialect`` without full
# annotations, so mypy flags a call to them as untyped. A zero-argument callable
# as the value type needs no ignore at the call site. MariaDB has no
# module-level factory, so its dialect class stands in for one.
_SA_DIALECT_FACTORIES: dict[str, typing.Callable[[], typing.Any]] = {
    "postgresql": psql.dialect,
    "sqlite": sqlite_dialect.dialect,
    "mssql": mssql.dialect,
    "mysql": mysql.dialect,
    # ``mariadb`` is a submodule of ``sqlalchemy.dialects.mysql``, and reaching
    # it as an attribute of ``mysql`` raises on SQLAlchemy 2.0.36 unless
    # something has already imported it, hence the by-name import above.
    "mariadb": mariadb_dialect.MariaDBDialect,
}

_PARTIAL_INDEX_DIALECTS = frozenset({"postgresql", "sqlite"})
_INCLUDE_INDEX_DIALECTS = frozenset({"postgresql", "mssql"})

# SQLAlchemy reports two dialect names for the one provider: ``mysql+pymysql://``
# is ``mysql`` and ``mariadb+pymysql://`` is ``mariadb``. Every branch that keys
# off the dialect name has to accept both, so they are named once here.
_MYSQL_DIALECTS = frozenset({"mysql", "mariadb"})

# The databases that read a ``NUMERIC`` with no precision as one with scale 0,
# by dialect name.
_DECIMAL_ROUNDING_DATABASES = {
    "mysql": "MySQL",
    "mariadb": "MariaDB",
    "mssql": "SQL Server",
}

# Protean pins the charset, because it stores 4-byte characters and a narrower
# charset silently truncates or raises on them. The collation is
# configurable through the ``collation`` config key, and must be one of this
# charset's, because MySQL rejects a mismatched pair at CREATE TABLE. Both are
# emitted as table defaults, which every column inherits.
#
# MySQL 8 defaults to ``utf8mb4_0900_ai_ci`` and MariaDB to
# ``utf8mb4_uca1400_ai_ci``. Both are accent-insensitive and case-insensitive.
# On a table that takes the server default, ``exact``, ``contains``,
# ``startswith`` and ``endswith`` would all match case-insensitively. The
# accent-sensitive, case-sensitive collation below restores the behaviour every
# other provider has. It is present on MySQL 8.0.1+ and on MariaDB 10.10+ (where
# it is an alias for ``utf8mb4_uca1400_as_cs``); an older MariaDB should set
# ``collation = "utf8mb4_bin"``.
_MYSQL_CHARSET = "utf8mb4"

# The accent- and case-sensitive utf8mb4 collation, spelled the way each server
# spells it. MySQL has had `utf8mb4_0900_as_cs` since 8.0.1 and has never had a
# `uca1400` name. MariaDB is the other way round: `utf8mb4_uca1400_as_cs` since
# 10.10, and the `utf8mb4_0900_*` aliases only from 11.4.5. Checked by creating
# a table on 10.6, 10.11, 11.4.4 and 11.4.13. Using one name for both fails at
# CREATE TABLE on every MariaDB before 11.4.5, 10.11 LTS included.
_MYSQL_DEFAULT_COLLATION = "utf8mb4_0900_as_cs"
_MARIADB_DEFAULT_COLLATION = "utf8mb4_uca1400_as_cs"

# The storage engine and row format the provider's guarantees are written
# against. Both are server settings the operator can change, so the tables
# Protean creates name them instead of hoping.
_MYSQL_ENGINE = "InnoDB"
_MYSQL_ROW_FORMAT = "DYNAMIC"

# InnoDB caps an index key at 3072 bytes, and a ``utf8mb4`` character takes up to
# 4 bytes. A primary key, a unique constraint and a declared index all need the
# full value, so they cannot cover a VARCHAR longer than 768 characters.
_MYSQL_MAX_INDEX_KEY_BYTES = 3072
_MYSQL_BYTES_PER_CHAR = 4
_MYSQL_MAX_INDEXED_VARCHAR = _MYSQL_MAX_INDEX_KEY_BYTES // _MYSQL_BYTES_PER_CHAR

# Width of a string identity column with no length of its own and no generated
# UUID text. On MySQL and MariaDB, a column referencing one takes the same width.
# Without an explicit length the column is the database's choice, which MSSQL
# rejects outright and MySQL maps to TEXT.
_IDENTITY_STRING_LENGTH = 255

# MySQL's ``DATETIME`` carries zero fractional-second digits unless the column
# says otherwise, so microseconds are dropped on write with no error. Protean
# writes microsecond-precision timestamps.
_MYSQL_DATETIME_FSP = 6


def check_index_ddl_dialect(dialect_name: str) -> None:
    """Reject a dialect name index DDL cannot be compiled for.

    An unknown name would otherwise fall through to the SQLite dialect, which compiles
    without complaint and hands back plausible DDL for the wrong database. The
    check is separate from the rendering so ``protean schema render`` can run it
    on every requested dialect up front, before it knows whether any element
    declares an index.

    The accepted names are ``RENDERED_INDEX_DIALECTS``, the same set
    ``validate_model_indexes`` accepts a ``RawIndex`` dialect against, so a dialect a
    domain can declare is always one the renderer can compile.
    """
    if dialect_name not in RENDERED_INDEX_DIALECTS:
        raise IncorrectUsageError(
            f"Unknown index DDL dialect '{dialect_name}'. "
            f"Supported: {', '.join(sorted(RENDERED_INDEX_DIALECTS))}."
        )


def _sql_lookup(
    provider: DatabasePort,
    lookup_name: str,
    column: str,
    value: typing.Any,
    model: typing.Any,
) -> "DefaultLookup":
    # Every lookup registered on ``SADatabase`` is a ``DefaultLookup``, which
    # declares ``as_expression``. ``get_lookup`` returns the wider type.
    lookup_class = typing.cast("type[DefaultLookup]", provider.get_lookup(lookup_name))
    return lookup_class(column, value, database_model_cls=model)


def _q_field_names(criteria: Q, names: QueryNames) -> set[str]:
    """Collect the domain names in the keys and ``F`` targets of ``criteria``, nested ones included."""
    found: set[str] = set()
    for child in criteria.children:
        if isinstance(child, Q):
            found |= _q_field_names(child, names)
            continue
        key, value = child
        found.add(names.parse(key)[0].key)
        if isinstance(value, F):
            found.add(value.name)
    return found


def _names_of(model: typing.Any) -> QueryNames:
    """Return the query names of ``model``, a mapped class or an ``orm.aliased`` copy of one."""
    return query_names(inspect(model).mapper.class_)


def _query_name(model: typing.Any, stored: str) -> QueryName | None:
    """Return the query name of the attribute ``model`` stores as ``stored``, if any."""
    # A lookup also accepts a mapped class that is no database model.
    if not hasattr(inspect(model).mapper.class_, "meta_"):
        return None
    return _names_of(model).by_stored.get(stored)


def _mapped_attribute(model: typing.Any, stored: str) -> typing.Any:
    """Return the attribute ``model`` maps to the column stored as ``stored``.

    A renamed column keeps the domain attribute on the model, as in
    ``name = sa.Column("full_name")``.
    """
    name = _query_name(model, stored)
    return getattr(model, stored if name is None else name.attribute)


def _dialect_of(model: typing.Any) -> typing.Any:
    """Return the dialect of the database ``model`` maps to, or ``None`` without an engine.

    ``model`` is a mapped class or an ``orm.aliased`` copy of one.
    """
    model_cls = inspect(model).mapper.class_
    return getattr(model_cls.__dict__.get("engine"), "dialect", None)


def _database_type(column_type: typing.Any, dialect: typing.Any) -> typing.Any:
    """Return the type that ``column_type`` becomes on the database of ``dialect``.

    The result is the variant for that database, or the type a ``TypeDecorator``
    wraps. ``MSSQLJSON`` is itself a ``TypeDecorator`` and stays. Without a
    dialect, ``column_type`` comes back unchanged.
    """
    if column_type is None or dialect is None:
        return column_type
    database_type = column_type.dialect_impl(dialect)
    while isinstance(database_type, TypeDecorator) and not isinstance(
        database_type, MSSQLJSON
    ):
        database_type = database_type.type_engine(dialect).dialect_impl(dialect)
    return database_type


def _holds_collection(column: typing.Any, dialect: typing.Any = None) -> bool:
    """Return whether ``column`` is an array or JSON column on the database of ``dialect``."""
    return isinstance(
        _database_type(getattr(column, "type", None), dialect),
        (sa_types.ARRAY, sa_types.JSON, MSSQLJSON),
    )


def _uuid_as_str(value: typing.Any) -> typing.Any:
    return str(value) if isinstance(value, uuid.UUID) else value


def _is_native_array(column: typing.Any) -> bool:
    """Return whether ``column`` is an array whose item type binds the Python value.

    Text in its place skips the item type's own conversion. ``UTCDateTime``
    then keeps a datetime's offset, and PostgreSQL refuses the ISO 8601 text of
    a negative ``timedelta``, such as ``-PT1H``.
    """
    column_type = getattr(column, "type", None)
    return isinstance(column_type, sa_types.ARRAY) and isinstance(
        column_type.item_type,
        (
            UTCDateTime,
            sa_types.DateTime,
            sa_types.Date,
            sa_types.Time,
            sa_types.Interval,
            sa_types.Numeric,
        ),
    )


def _stores_json_form(column: typing.Any, dialect: typing.Any = None) -> bool:
    """Return whether ``column`` holds its value in JSON form, as JSON or as an array."""
    return _holds_collection(column, dialect) and not _is_native_array(column)


def _utc_items(value: typing.Any) -> typing.Any:
    """Return a datetime, or a list or tuple of them, with each aware one in UTC.

    A write and a filter both apply it, because JSON text compares as text and
    equal instants need one offset. A naive datetime stays naive. A dict comes
    back unchanged, so a datetime in it keeps its offset.
    """
    if isinstance(value, _datetime):
        return value if value.utcoffset() is None else value.astimezone(UTC)
    if isinstance(value, (list, tuple)):
        return [_utc_items(item) for item in value]
    return value


def _bind_value_for(
    column: typing.Any, value: typing.Any, dialect: typing.Any = None
) -> typing.Any:
    """Return ``value`` in the form ``column`` stores, for a filter or a single value.

    For a string column, a ``UUID`` alone or inside a list or tuple becomes its
    hyphenated string. For a column that stores a JSON form, a list, a tuple, a
    dict or one ``bytes`` item becomes its JSON form. Any other ``value`` comes
    back unchanged. ``dialect`` picks the column's type when the type differs
    between databases.
    """
    if _stores_json_form(column, dialect):
        if not isinstance(value, (list, tuple, dict, bytes)):
            return value
        return json_form(_utc_items(value))
    # SQLAlchemy infers a ``Uuid`` bind type for a bare ``UUID``. That type
    # renders 32 hex digits on SQLite and MySQL and a native uuid on PostgreSQL,
    # and none of these equals the hyphenated string a string column holds.
    # A ``relationship()`` attribute has no ``type``.
    if not isinstance(getattr(column, "type", None), sa_types.String):
        return value
    if isinstance(value, tuple):
        return tuple(_uuid_as_str(item) for item in value)
    if isinstance(value, list):
        return [_uuid_as_str(item) for item in value]
    return _uuid_as_str(value)


def _update_value_for(column: typing.Any, value: typing.Any) -> typing.Any:
    """Return ``value`` in the form a save writes to ``column``.

    A list, a tuple or a dict becomes its JSON form, except on a native array
    column. Any other ``value`` takes the form a filter compares.
    """
    if isinstance(value, (list, tuple, dict)) and not _is_native_array(column):
        return json_form(_utc_items(value))
    return _bind_value_for(column, value)


def _partial_index_predicate(
    criteria: Q, names: QueryNames, column_for: Callable[[str], typing.Any]
) -> typing.Any:
    """Compile an ``Index`` ``where=`` predicate into a SQLAlchemy expression.

    ``column_for`` returns the column of a domain name.
    """
    clauses = []
    for child in criteria.children:
        if isinstance(child, Q):
            clauses.append(_partial_index_predicate(child, names, column_for))
            continue

        key, value = child
        name, op = names.parse(key)
        if op not in _PARTIAL_INDEX_OPS:
            raise IncorrectUsageError(
                f"Lookup '{op}' is not supported in a partial-index `where=` "
                f"predicate. Supported: {sorted(_PARTIAL_INDEX_OPS)}."
            )
        column = column_for(name.key)
        target = (
            column_for(value.name)
            if isinstance(value, F)
            else _bind_value_for(column, value)
        )
        clauses.append(_PARTIAL_INDEX_OPS[op](column, target))

    combined = and_(*clauses) if criteria.connector == criteria.AND else or_(*clauses)
    return ~combined if criteria.negated else combined


def _index_dialect_kwargs(
    index: ProteanIndex,
    name: str,
    column_for: Callable[[str], typing.Any],
    names: QueryNames,
    dialect_name: str,
    owner_name: str,
    warn: bool = True,
) -> dict[str, typing.Any]:
    """Return the SQLAlchemy ``Index`` kwargs for ``index`` on ``dialect_name``.

    Drops ``where=`` or ``include=`` when the dialect cannot express it, and
    logs a warning when ``warn`` is true.
    """
    kwargs: dict[str, typing.Any] = {"unique": index.unique}

    if index.where is not None:
        if dialect_name in _PARTIAL_INDEX_DIALECTS:
            kwargs[f"{dialect_name}_where"] = _partial_index_predicate(
                index.where, names, column_for
            )
        elif warn:
            logger.warning(
                "Partial index '%s' on '%s' declares where=, which the '%s' "
                "dialect does not support; emitting a full index instead.",
                name,
                owner_name,
                dialect_name,
            )

    if index.include:
        if dialect_name in _INCLUDE_INDEX_DIALECTS:
            kwargs[f"{dialect_name}_include"] = [
                names.stored_name(f) for f in index.include
            ]
        elif warn:
            logger.warning(
                "Index '%s' on '%s' declares include=, which the '%s' dialect "
                "does not support; emitting an index without covering columns.",
                name,
                owner_name,
                dialect_name,
            )

    return kwargs


# The ``RawIndex`` declarations of each model table whose dialect matches the
# provider's. They are kept beside the table, not in ``Table.info``, because
# Alembic writes ``info`` into every migration that creates the table.
_raw_indexes_by_table: weakref.WeakKeyDictionary[Table, list[RawIndex]] = (
    weakref.WeakKeyDictionary()
)


def _raw_indexes_of(table: Table) -> list[RawIndex]:
    return _raw_indexes_by_table.get(table, [])


def _make_sa_indexes(
    declared: typing.Any,
    column_for: Callable[[str], typing.Any],
    names: QueryNames,
    table_name: str,
    dialect_name: str,
    owner_name: str,
) -> list[SAIndex]:
    """Translate ``Index`` declarations into SQLAlchemy indexes.

    ``column_for`` returns the column of a domain name, so the mapped model and
    the DDL renderer both use this function. ``names`` gives the stored name of
    each domain name.
    """
    sa_indexes: list[SAIndex] = []

    for index in declared:
        if not isinstance(index, ProteanIndex):
            continue

        name = index.resolved_name(table_name, names)
        columns = [
            column_for(f).desc() if f in index.desc else column_for(f)
            for f in index.fields
        ]
        kwargs = _index_dialect_kwargs(
            index, name, column_for, names, dialect_name, owner_name
        )
        sa_indexes.append(SAIndex(name, *columns, **kwargs))

    return sa_indexes


# The dialects that sort NULL as the smallest value. A sort on a nullable column
# puts a NULL-placement key before the column there, and each declared index on
# a nullable column gains a sort index that holds the same key, except on MySQL
# before 8.0.13.
_NULL_SORT_INDEX_DIALECTS = frozenset({"sqlite", "mysql", "mariadb", "mssql"})
# MySQL before 8.0.13 refuses CREATE INDEX with a functional key part.
_MYSQL_FUNCTIONAL_KEY_PART_MIN_VERSION = (8, 0, 13)
# The ``Index.info`` key that marks a sort index.
NULL_SORT_INDEX_INFO_KEY = "protean_null_sort"

# The dialects whose sort index reads the NULL-placement key from a generated
# column. MariaDB has no expression index. SQL Server indexes an expression only
# through a computed column.
_GENERATED_NULL_KEY_DIALECTS = frozenset({"mariadb", "mssql"})

# The generated NULL-placement key columns of each model table, keyed by the
# name of the column each one tests. Kept beside the table for the same reason
# as ``_raw_indexes_by_table``.
_null_key_columns_by_table: weakref.WeakKeyDictionary[Table, dict[str, Column[int]]] = (
    weakref.WeakKeyDictionary()
)


def _null_sort_key(column: typing.Any) -> typing.Any:
    """Return the NULL-placement key of ``column``: 1 for NULL, 0 otherwise.

    The 1 and 0 render as SQL literals. SQLite matches an expression index only
    against literals, so a bound parameter would keep the sort index from
    serving the sort.
    """
    return case((column.is_(None), literal_column("1")), else_=literal_column("0"))


def _fit_identifier(name: str, max_length: int, *, in_bytes: bool = False) -> str:
    """Return ``name``, shortened and suffixed with its hash when over ``max_length``.

    With ``in_bytes``, ``max_length`` counts UTF-8 bytes, and the name is cut
    at a character boundary.
    """
    encoded = name.encode()
    if (len(encoded) if in_bytes else len(name)) <= max_length:
        return name
    digest = hashlib.sha1(encoded, usedforsecurity=False).hexdigest()[:8]
    keep = max_length - len(digest) - 1
    if in_bytes:
        return f"{encoded[:keep].decode(errors='ignore')}_{digest}"
    return f"{name[:keep]}_{digest}"


def _max_identifier_length(dialect: typing.Any) -> int:
    """Return the longest identifier the server of ``dialect`` accepts."""
    # SQLAlchemy reports 255 for MySQL and MariaDB, and both servers allow 64.
    if dialect.name in ("mysql", "mariadb") or getattr(dialect, "is_mariadb", False):
        return _MYSQL_MAX_IDENTIFIER_LENGTH
    return int(dialect.max_identifier_length)


def _null_sort_dialect(
    dialect: typing.Any, options: Mapping[str, typing.Any]
) -> str | None:
    """Return the dialect to build sort indexes for, or ``None`` to build none.

    ``options`` are the provider's ``_type_options``. A ``mysql+pymysql://``
    URI reports ``mysql`` until its first connection finds a MariaDB server.
    Protean builds no sort index when a MySQL server reports a version before
    8.0.13.
    """
    if not options.get("null_sort_indexes", True):
        return None
    name = "mariadb" if getattr(dialect, "is_mariadb", False) else dialect.name
    server_version_info = getattr(dialect, "server_version_info", None)
    if (
        name == "mysql"
        and server_version_info is not None
        and server_version_info < _MYSQL_FUNCTIONAL_KEY_PART_MIN_VERSION
    ):
        return None
    return name if name in _NULL_SORT_INDEX_DIALECTS else None


def _null_key_column(
    table: Table, column: Column[typing.Any], max_length: int, owner_name: str
) -> Column[int]:
    """Return the generated column that holds ``column``'s NULL-placement key.

    The first call for ``column`` adds the generated column to ``table``. The
    mapper never sees it, so it is not a field of the entity.

    Raises:
        IncorrectUsageError: ``table`` already has a column with the generated
            column's name.
    """
    key_columns = _null_key_columns_by_table.setdefault(table, {})
    if column.name not in key_columns:
        name = _fit_identifier(f"_nl_{column.name}", max_length)
        if name in table.c:
            raise IncorrectUsageError(
                f"'{owner_name}' has a column named '{name}', the name of the "
                f"generated column that holds the NULL-placement key of "
                f"'{column.name}'. Rename the column, or set "
                f"null_sort_indexes = false on the database."
            )
        key_column = Column(name, sa_types.Integer, Computed(_null_sort_key(column)))
        table.append_column(key_column)
        key_columns[column.name] = key_column
    return key_columns[column.name]


def _sort_index_parts(
    table: Table,
    column: Column[typing.Any],
    descending: bool,
    dialect_name: str,
    max_length: int,
    owner_name: str,
) -> list[typing.Any]:
    """Return the sort index key parts for one field.

    The parts are the field's NULL-placement key when the column is nullable,
    then the column.
    """
    parts: list[typing.Any] = []
    if column.nullable:
        if dialect_name in _GENERATED_NULL_KEY_DIALECTS:
            parts.append(_null_key_column(table, column, max_length, owner_name))
        elif dialect_name == "mysql":
            # MySQL reads a functional key part only inside its own parentheses.
            parts.append(Grouping(_null_sort_key(column)))
        else:
            parts.append(_null_sort_key(column))
    parts.append(column)
    return [part.desc() for part in parts] if descending else parts


def _add_null_sort_indexes(model_cls: typing.Any, raw_names: set[str]) -> None:
    """Add a sort index for each declared ``Index`` that covers a nullable column.

    Each sort index goes on the model's table.

    ``raw_names`` are the names of the table's ``RawIndex`` declarations.

    The sort index puts each nullable column's NULL-placement key before the
    column, so a sort that places NULL last ascending can read the index in
    order. The plain index stays, and filters keep using it. PostgreSQL, a
    provider with ``null_sort_indexes = false``, a MySQL server before 8.0.13,
    and :func:`render_index_ddl` build no sort index.
    """
    engine_dialect = model_cls.__dict__["engine"].dialect
    dialect_name = _null_sort_dialect(
        engine_dialect, model_cls.__dict__.get("_type_options") or {}
    )
    if dialect_name is None:
        return

    entity_cls = model_cls.__dict__["meta_"].part_of
    table = model_cls.__table__
    names = query_names(model_cls)
    max_length = _max_identifier_length(engine_dialect)

    def column_for(field_name: str) -> typing.Any:
        return table.c[names.stored_name(field_name)]

    for index in getattr(entity_cls.meta_, "indexes", ()) or ():
        if not isinstance(index, ProteanIndex):
            continue
        columns = [column_for(f) for f in index.fields]
        if not any(column.nullable for column in columns):
            continue
        if not _sort_index_fits(
            dialect_name, engine_dialect, index, columns, column_for
        ):
            continue

        parts = []
        for field_name, column in zip(index.fields, columns, strict=True):
            parts.extend(
                _sort_index_parts(
                    table,
                    column,
                    field_name in index.desc,
                    dialect_name,
                    max_length,
                    entity_cls.__name__,
                )
            )
        index_name = index.resolved_name(table.name, names)
        name = _fit_identifier(f"{index_name}_nl", max_length)
        _check_sort_index_name(name, index_name, table, raw_names, entity_cls.__name__)
        kwargs = _index_dialect_kwargs(
            index,
            name,
            column_for,
            names,
            dialect_name,
            entity_cls.__name__,
            warn=False,
        )
        # The plain index enforces any uniqueness.
        kwargs["unique"] = False
        # A ``Column`` bound to ``table`` attaches the index to it.
        SAIndex(name, *parts, info={NULL_SORT_INDEX_INFO_KEY: True}, **kwargs)


def _check_sort_index_name(
    name: str,
    index_name: str,
    table: Table,
    raw_names: set[str],
    owner_name: str,
) -> None:
    """Raise ``IncorrectUsageError`` when a declared or raw index of ``table`` holds ``name``.

    ``name`` is the sort index name, and ``index_name`` the name of the index it
    serves.
    """
    if name in raw_names or any(existing.name == name for existing in table.indexes):
        raise IncorrectUsageError(
            f"'{owner_name}' declares an index named '{name}', the name of the "
            f"sort index for '{index_name}'. Rename the "
            f"index, or set null_sort_indexes = false on the database."
        )


# InnoDB caps an index at 16 key parts.
_MYSQL_MAX_INDEX_KEY_PARTS = 16
_MYSQL_MAX_IDENTIFIER_LENGTH = 64
# Each NULL-placement key is an integer key part of 4 bytes on every database.
_NULL_SORT_KEY_BYTES = 4


def _sort_index_fits(
    dialect_name: str,
    dialect: typing.Any,
    index: ProteanIndex,
    columns: list[typing.Any],
    column_for: Callable[[str], typing.Any],
) -> bool:
    """Return True when the database can hold the sort index for ``index``.

    The sort index adds a 4-byte key part for each nullable column. A declared
    index within that margin of the database's key limits gets no sort index,
    and a sort on its fields sorts the matching rows.
    """
    if dialect_name in ("mysql", "mariadb"):
        return _fits_innodb_sort_key(index, columns, column_for)
    if dialect_name == "mssql":
        return _fits_mssql_sort_key(columns, dialect)
    return True


def _fits_innodb_sort_key(
    index: ProteanIndex,
    columns: list[typing.Any],
    column_for: Callable[[str], typing.Any],
) -> bool:
    """Return True when the sort index stays within InnoDB's key limits.

    InnoDB allows 16 key parts and 3072 key bytes.
    """
    keys = sum(1 for column in columns if column.nullable)
    width, _, _ = _mysql_index_key_width_from_columns(index, column_for)
    return (
        len(columns) + keys <= _MYSQL_MAX_INDEX_KEY_PARTS
        and width + keys * _NULL_SORT_KEY_BYTES <= _MYSQL_MAX_INDEX_KEY_BYTES
    )


# SQL Server caps a nonclustered index key at 1700 bytes and 32 key columns.
_MSSQL_MAX_INDEX_KEY_BYTES = 1700
_MSSQL_MAX_INDEX_KEY_COLUMNS = 32
_MSSQL_FIXED_KEY_WIDTHS = {
    "BIT": 1,
    "TINYINT": 1,
    "SMALLINT": 2,
    "INT": 4,
    "INTEGER": 4,
    "BIGINT": 8,
    "REAL": 4,
    "SMALLMONEY": 4,
    "MONEY": 8,
    "DATE": 3,
    "TIME": 5,
    "SMALLDATETIME": 4,
    "DATETIME": 8,
    "DATETIME2": 8,
    "DATETIMEOFFSET": 10,
    "UNIQUEIDENTIFIER": 16,
}
# The bytes of a DECIMAL by the most digits each width holds.
_MSSQL_DECIMAL_KEY_WIDTHS = ((9, 5), (19, 9), (28, 13), (38, 17))
_MSSQL_BYTES_PER_CHAR = {
    "CHAR": 1,
    "VARCHAR": 1,
    "BINARY": 1,
    "VARBINARY": 1,
    "NCHAR": 2,
    "NVARCHAR": 2,
}


def _fits_mssql_sort_key(columns: list[typing.Any], dialect: typing.Any) -> bool:
    """Return True when the sort index stays within SQL Server's key limits.

    SQL Server allows 32 key columns and 1700 key bytes.
    """
    keys = sum(1 for column in columns if column.nullable)
    width = sum(_mssql_column_key_width(column.type, dialect) for column in columns)
    return (
        len(columns) + keys <= _MSSQL_MAX_INDEX_KEY_COLUMNS
        and width + keys * _NULL_SORT_KEY_BYTES <= _MSSQL_MAX_INDEX_KEY_BYTES
    )


def _mssql_column_key_width(column_type: typing.Any, dialect: typing.Any) -> int:
    """Return the most bytes a SQL Server ``column_type`` column adds to an index key.

    A type not listed adds nothing, as in the InnoDB check, so an exotic column
    never loses its sort index on a guess.
    """
    try:
        ddl = str(column_type.compile(dialect=dialect)).upper()
    except CompileError:
        return 0
    match = re.match(r"\s*(\w+)\s*(?:\(\s*(\d+)(?:\s*,\s*\d+)?\s*\))?", ddl)
    if match is None:
        return 0
    base_type, size = match.group(1), match.group(2)
    if base_type in _MSSQL_BYTES_PER_CHAR:
        return _MSSQL_BYTES_PER_CHAR[base_type] * int(size or 1)
    if base_type in ("NUMERIC", "DECIMAL"):
        precision = int(size or 18)
        return next(
            (width for limit, width in _MSSQL_DECIMAL_KEY_WIDTHS if precision <= limit),
            17,
        )
    if base_type == "FLOAT":
        return 4 if size is not None and int(size) <= 24 else 8
    return _MSSQL_FIXED_KEY_WIDTHS.get(base_type, 0)


def _null_sort_indexes_setting(name: str, config: Mapping[str, typing.Any]) -> bool:
    """Return the database's ``null_sort_indexes`` setting, ``True`` when absent.

    Raises:
        ConfigurationError: The value is not a boolean.
    """
    value = config.get("null_sort_indexes", True)
    # A TOML string such as "false" would read as true.
    if not isinstance(value, bool):
        raise ConfigurationError(
            f"Database '{name}' sets null_sort_indexes={value!r}. It must be "
            f"a boolean, written true or false with no quotes."
        )
    return value


def _merge_table_args(
    existing: typing.Any,
    sa_indexes: list[SAIndex],
    table_kwargs: dict[str, typing.Any] | None = None,
) -> tuple[typing.Any, ...]:
    """Append SQLAlchemy ``Index`` objects and table kwargs to ``__table_args__``.

    ``existing`` may be a dict of table kwargs, a tuple of positional args, or a
    tuple whose last element is a dict of table kwargs. A trailing dict stays
    last. Every model setting is kept, except the keys in ``table_kwargs``,
    which hold the provider's charset and collation and override the model's.

    MySQL needs the charset and the collation to agree. A model that set only
    ``mysql_charset`` would get the provider's collation with a different
    charset, and MySQL rejects that table with error 1253. Setting both would be
    worse: it silently drops the case-sensitive collation every string lookup
    in the framework depends on.
    """
    indexes = tuple(sa_indexes)
    extra = dict(table_kwargs or {})

    if not existing:
        return (*indexes, extra) if extra else indexes
    if isinstance(existing, dict):
        return (*indexes, {**existing, **extra})
    existing = tuple(existing)
    if existing and isinstance(existing[-1], dict):
        return (*existing[:-1], *indexes, {**existing[-1], **extra})
    return (*existing, *indexes, extra) if extra else (*existing, *indexes)


def _mysql_table_kwargs(
    dialect_name: str, options: dict[str, typing.Any]
) -> dict[str, typing.Any]:
    """Return the table kwargs for MySQL or MariaDB, and none for other dialects.

    SQLAlchemy ignores a dialect prefix that does not match the dialect name.
    ``mysql_charset`` on the ``mariadb`` dialect emits no ``CHARSET`` clause
    and raises nothing, so the prefix comes from the live dialect name.

    The provider names the engine and the row format, because two of its
    guarantees depend on them. ADR-0027 makes the Unit of Work one real
    transaction. A MyISAM table cannot give one, and ``default_storage_engine``
    is an operator setting. The width guard checks against a 3072-byte index
    key, the limit for the ``DYNAMIC`` and ``COMPRESSED`` row formats. The
    limit for ``COMPACT`` and ``REDUNDANT`` is 767 bytes, and the guard would
    pass a key the server then refuses.
    """
    if dialect_name not in _MYSQL_DIALECTS:
        return {}
    return {
        f"{dialect_name}_charset": _MYSQL_CHARSET,
        f"{dialect_name}_collate": options.get("collation")
        or (
            _MARIADB_DEFAULT_COLLATION
            if dialect_name == "mariadb"
            else _MYSQL_DEFAULT_COLLATION
        ),
        f"{dialect_name}_engine": _MYSQL_ENGINE,
        f"{dialect_name}_row_format": _MYSQL_ROW_FORMAT,
    }


def _owns_schema_through_a_custom_model(
    entity_cls: typing.Any, database_type: str
) -> bool:
    """Return whether a custom database model declares this entity's columns.

    ``database_type`` is the provider's database type, ``mysql`` or ``mssql``.
    A model registered with no database type counts for every provider.

    The offline renderer has no engine and builds a temporary table. It cannot
    see the columns a custom model declares. A check on the entity's fields
    would reject an index over a column the model narrowed. It would also pass
    an index over a column the model widened. The renderer skips these
    entities, and ``protean db setup`` checks them against the real columns.

    MariaDB has no database type of its own, so a model for either server is
    registered under ``mysql``.
    """
    return _registered_database_model(entity_cls, database_type) is not None


def _registered_database_model(
    entity_cls: typing.Any, database_type: str
) -> typing.Any | None:
    """Return the database model registered for ``entity_cls`` and ``database_type``.

    A model registered with no database type counts for every provider. Returns
    ``None`` when no domain context is active or no model matches.
    """
    if _domain_context_stack.top is None:
        return None
    registered = current_domain._database_models.get(
        _fully_qualified_name(entity_cls), {}
    )
    return registered.get(database_type) or registered.get(None)


# InnoDB sizes an index key part by the column's storage width, and applies the
# 3072-byte cap to the whole key, so a non-string column in a composite index
# counts too. Measured against MySQL 8.4 and MariaDB 11.4, which agree exactly:
# `VARCHAR(768)` utf8mb4 fills the budget on its own, and adding an `INT` to the
# index is refused.
_MYSQL_FIXED_KEY_WIDTHS: dict[typing.Any, int] = {
    sa_types.Boolean: 1,  # TINYINT
    sa_types.SmallInteger: 2,
    sa_types.Integer: 4,
    _IntegerIdentity: 4,
    sa_types.BigInteger: 8,
    sa_types.Date: 3,
}

# MySQL turns ``FLOAT(p)`` into a DOUBLE once ``p`` passes this, and doubles the
# storage with it. The manual says the switch is at 24. The constant follows
# both servers, which store FLOAT(24) in four bytes and FLOAT(25) in eight.
_MYSQL_FLOAT_MAX_SINGLE_PRECISION = 24

# Bytes a DECIMAL's digits pack into: four per nine digits, then this much for
# what is left over, applied to the integer and fractional parts separately.
_MYSQL_DECIMAL_LEFTOVER_BYTES = (0, 1, 1, 2, 2, 3, 3, 4, 4)

# A DATETIME is five bytes plus its fractional-second digits, one byte per two.
# A TIME is three bytes plus the same.
_MYSQL_DATETIME_BASE_BYTES = 5
_MYSQL_TIME_BASE_BYTES = 3


def _mysql_decimal_key_width(precision: int | None, scale: int | None) -> int:
    """Return the bytes a DECIMAL column contributes to an index key.

    With no precision declared the column is the server default,
    ``DECIMAL(10,0)``.
    """
    precision = 10 if precision is None else precision
    scale = 0 if scale is None else scale
    integer_digits = max(precision - scale, 0)

    def packed(digits: int) -> int:
        return (digits // 9) * 4 + _MYSQL_DECIMAL_LEFTOVER_BYTES[digits % 9]

    return packed(integer_digits) + packed(scale)


def _mysql_datetime_key_width(fsp: int | None) -> int:
    return _MYSQL_DATETIME_BASE_BYTES + ((fsp or 0) + 1) // 2


def _mysql_time_key_width(fsp: int | None) -> int:
    return _MYSQL_TIME_BASE_BYTES + ((fsp or 0) + 1) // 2


def _mysql_fixed_column_key_width(column_type: typing.Any) -> int:
    """Return the bytes a non-string mapped column contributes to an index key.

    The lookup walks the MRO, so a dialect subclass is measured as its own
    type. MySQL's ``DATETIME`` and ``TIME`` carry the fractional-second digits
    the provider pins, and an ``Interval`` is measured as the ``DATETIME`` that
    stores it. ``BigInteger`` is found before ``Integer``. A type not listed
    contributes nothing, which keeps an exotic column from being rejected on a
    guess. One that overruns still gets MySQL's own error.
    """
    if isinstance(column_type, (UTCDateTime, sa_types.Interval)):
        column_type = column_type.impl_instance
    if isinstance(column_type, sa_types.DateTime):
        return _mysql_datetime_key_width(getattr(column_type, "fsp", None))
    if isinstance(column_type, sa_types.Time):
        return _mysql_time_key_width(getattr(column_type, "fsp", None))

    # ``Double``, ``DOUBLE`` and ``REAL`` all subclass ``Float``, so the MRO
    # would find the four-byte entry for columns MySQL stores in eight. REAL is
    # a DOUBLE unless the server runs with ``REAL_AS_FLOAT``, which is off by
    # default. Counting it as eight over-counts only there, and only for a key
    # within four bytes of the cap.
    if isinstance(column_type, sa_types.Float):
        precision = getattr(column_type, "precision", None)
        if isinstance(column_type, (sa_types.Double, sa_types.REAL)) or (
            precision is not None and precision > _MYSQL_FLOAT_MAX_SINGLE_PRECISION
        ):
            return 8
        return 4

    for klass in type(column_type).__mro__:
        if klass in _MYSQL_FIXED_KEY_WIDTHS:
            return _MYSQL_FIXED_KEY_WIDTHS[klass]
        if klass is sa_types.Numeric:
            return _mysql_decimal_key_width(
                getattr(column_type, "precision", None),
                getattr(column_type, "scale", None),
            )
    return 0


def _mysql_fixed_field_key_width(field_obj: typing.Any) -> int:
    """Return the bytes a non-string declared field contributes to an index key.

    ``_mysql_column_type`` maps a ``datetime`` or ``timedelta`` field to
    ``DATETIME(6)`` and a ``time`` field to ``TIME(6)``, so each is measured at
    that precision here.
    """
    python_type = _resolve_python_type(field_obj)
    if python_type is bool:
        return _MYSQL_FIXED_KEY_WIDTHS[sa_types.Boolean]
    if python_type is int:
        return _MYSQL_FIXED_KEY_WIDTHS[sa_types.Integer]
    if python_type is float:
        # A ``Float`` field maps to a bare ``FLOAT``, which is four bytes. The
        # eight-byte types only arrive through a custom model, which the
        # renderer cannot see anyway.
        return 4
    if python_type is _date:
        return _MYSQL_FIXED_KEY_WIDTHS[sa_types.Date]
    if python_type in (_datetime, _timedelta):
        return _mysql_datetime_key_width(_MYSQL_DATETIME_FSP)
    if python_type is _time:
        return _mysql_time_key_width(_MYSQL_DATETIME_FSP)
    if python_type is decimal.Decimal:
        return _mysql_decimal_key_width(
            getattr(field_obj, "precision", None), getattr(field_obj, "scale", None)
        )
    if python_type is uuid.UUID:
        return _mysql_identity_key_width(GUID)
    return 0


def _mysql_identity_key_width(column_type: typing.Any) -> int:
    """Return the bytes an identity column of ``column_type`` adds to an index key.

    ``column_type`` is ``String``, ``GUID`` or a key of
    ``_MYSQL_FIXED_KEY_WIDTHS``. A string identity with no known length is
    VARCHAR(255), a UUID is CHAR(32), and an integer is INT, which takes four
    bytes. A ``VARCHAR(768)`` fills the 3072-byte cap alone, so an index over
    it and an integer identity needs 3076 bytes, and MySQL refuses it.
    """
    if column_type is sa_types.String:
        return _IDENTITY_STRING_LENGTH * _MYSQL_BYTES_PER_CHAR
    if column_type is GUID:
        return 32 * _MYSQL_BYTES_PER_CHAR
    return _MYSQL_FIXED_KEY_WIDTHS[column_type]


def _mysql_identifier_key_width(field_obj: typing.Any) -> int | None:
    """Return the key width of an identifier or association column.

    Returns ``None`` for any other field.
    """
    # An association column takes the type of the identifier it holds. A
    # ``_ReferenceField`` is not a ``ResolvedField``, so it has to be handled
    # ahead of that check.
    if type(field_obj) is _ReferenceField:
        target_id = _link_target_id_field(field_obj)
        if target_id is None:
            return _mysql_identity_key_width(_get_identity_type())
        field_obj = target_id

    if not (isinstance(field_obj, ResolvedField) and field_obj.identifier):
        return None
    column_type = _identifier_column_type(field_obj)
    if column_type is sa_types.String:
        return _identifier_string_length(field_obj) * _MYSQL_BYTES_PER_CHAR
    if column_type is GUID or (column_type in _MYSQL_FIXED_KEY_WIDTHS):
        return _mysql_identity_key_width(column_type)
    return _mysql_fixed_field_key_width(field_obj)


def _mysql_field_key_width(
    field_name: str,
    field_obj: typing.Any,
    unbounded: list[str],
    json_columns: list[str],
) -> int:
    """Return the InnoDB key width in bytes of one field an index names.

    Appends ``field_name`` to ``unbounded`` when the field is stored as
    ``TEXT`` or BLOB, and to ``json_columns`` when it is stored as ``JSON``.
    Such a field, and a field that is not a mapped column, gives 0.
    """
    if _column_resolved_type(field_obj) is bytes:
        unbounded.append(field_name)
        return 0

    identifier_width = _mysql_identifier_key_width(field_obj)
    if identifier_width is not None:
        return identifier_width

    # A ``ValueObjectList`` is not a ``ResolvedField`` either. It maps to
    # JSON, or to a BLOB when ``pickled``, and neither is indexable. The
    # live path refuses both from the column, so the renderer reads the
    # same verdict off the field.
    if isinstance(field_obj, ValueObjectList):
        if getattr(field_obj, "pickled", False):
            unbounded.append(field_name)
        else:
            json_columns.append(field_name)
        return 0

    if not isinstance(field_obj, ResolvedField):
        return 0

    if _resolve_python_type(field_obj) in (dict, list) and not getattr(
        field_obj, "pickled", False
    ):
        json_columns.append(field_name)
        return 0

    if _resolve_python_type(field_obj) is not str:
        return _mysql_fixed_field_key_width(field_obj)
    if field_obj.max_length:
        return field_obj.max_length * _MYSQL_BYTES_PER_CHAR
    unbounded.append(field_name)
    return 0


def _mysql_index_key_width(
    index: typing.Any, entity_cls: typing.Any
) -> tuple[int, list[str], list[str]]:
    """Measure the InnoDB key width of the fields ``index`` names.

    Returns:
        A tuple of the key width in bytes, the names of fields stored as
        ``TEXT`` or BLOB, and the names of fields stored as ``JSON``. Every
        sized column counts toward the width, and a string field counts 4
        bytes per character of ``max_length``. The ``TEXT``, BLOB and ``JSON``
        fields get no width, because MySQL cannot index them in full.
    """
    width = 0
    unbounded: list[str] = []
    json_columns: list[str] = []
    names = QueryNames(entity_cls)
    for field_name in index.fields:
        field_obj = _index_field(field_name, names)
        width += _mysql_field_key_width(field_name, field_obj, unbounded, json_columns)
    return width, unbounded, json_columns


def _mysql_index_key_width_from_columns(
    index: typing.Any, column_for: Callable[[str], typing.Any]
) -> tuple[int, list[str], list[str]]:
    """Measure the InnoDB key width of the columns ``index`` names.

    Returns the same tuple as ``_mysql_index_key_width``. A custom database
    model sets its own column widths, and InnoDB measures the column. A check
    on the field would reject an index over a column the model narrowed. It
    would also pass one over a column the model widened, which MySQL then
    refuses with error 1071.
    """
    width = 0
    unbounded: list[str] = []
    json_columns: list[str] = []
    for field_name in index.fields:
        column_type = getattr(column_for(field_name), "type", None)

        if isinstance(column_type, sa_types.JSON):
            json_columns.append(field_name)
            continue

        if isinstance(column_type, GUID):
            # CHAR(32) on MySQL, per ``GUID.load_dialect_impl``.
            width += 32 * _MYSQL_BYTES_PER_CHAR
            continue

        # ``Text`` subclasses ``String`` and accepts a length hint, which MySQL
        # ignores: ``Text(100)`` is still a TEXT column and still needs a
        # prefix length to be indexed. So the subclass is checked first, and
        # its ``length`` is not read. A binary column is a BLOB and has the
        # same problem, with the same error, 1170. ``PickleType`` is named
        # because it is a ``TypeDecorator`` over ``LargeBinary`` and so is not
        # an instance of it. MySQL's own BLOB types do not subclass
        # ``LargeBinary`` either.
        if isinstance(
            column_type,
            (
                sa_types.Text,
                sa_types.LargeBinary,
                sa_types.PickleType,
                mysql.TINYBLOB,
                mysql.MEDIUMBLOB,
                mysql.LONGBLOB,
            ),
        ):
            unbounded.append(field_name)
            continue

        if not isinstance(column_type, sa_types.String):
            width += _mysql_fixed_column_key_width(column_type)
            continue
        if column_type.length:
            width += column_type.length * _MYSQL_BYTES_PER_CHAR
        else:
            unbounded.append(field_name)
    return width, unbounded, json_columns


def _check_mysql_index_key_widths(
    declared: typing.Any,
    entity_cls: typing.Any,
    column_for: Callable[[str], typing.Any] | None = None,
) -> None:
    """Reject a declared ``Index`` whose key cannot fit InnoDB's 3072-byte cap.

    The column-level guard in the model builder sees only a field's own
    ``identifier`` and ``unique`` flags. Without this check, an index declared
    through ``Index(...)`` fails at ``create_all()`` with MySQL's ``Specified
    key was too long``, which names no field. Composite indexes are summed,
    since InnoDB caps the whole key.

    With ``column_for``, the check measures the model's columns, which InnoDB
    caps. The offline renderer passes no ``column_for``, because its temporary
    table has no real column types. The check then measures the declared
    fields.
    """
    for index in declared:
        if not isinstance(index, ProteanIndex):
            continue

        if column_for is None:
            width, unbounded, json_columns = _mysql_index_key_width(index, entity_cls)
        else:
            width, unbounded, json_columns = _mysql_index_key_width_from_columns(
                index, column_for
            )
        _reject_unindexable_mysql_key(index, entity_cls, width, unbounded, json_columns)


def _unbounded_key_remedy(
    unbounded: list[str], names: QueryNames, string_remedy: str
) -> str:
    """Return the advice for an index over the ``unbounded`` fields.

    ``string_remedy`` advises on a string field, and names it as ``{field}``.
    No length bounds a ``bytes`` field, so it gets advice of its own.
    """
    binary = [
        field_name
        for field_name in unbounded
        if _column_resolved_type(_index_field(field_name, names)) is bytes
    ]
    if not binary:
        return string_remedy.format(field="the field")

    remedy = (
        f"Leave {', '.join(binary)} out of the index, or declare a "
        f"VARBINARY(n) column for it in a custom database model."
    )
    others = [field_name for field_name in unbounded if field_name not in binary]
    if not others:
        return remedy
    return f"{remedy} {string_remedy.format(field=', '.join(others))}"


def _index_field(field_name: str, names: QueryNames) -> typing.Any:
    """Return the field an index names, unwrapped from any ``_ShadowField``."""
    field_obj: typing.Any = names.resolve(field_name).field
    # A value-object attribute arrives as a ``_ShadowField`` wrapping the
    # value object's own field. Unwrap it the way the model mapper does.
    return field_obj.field_obj if isinstance(field_obj, _ShadowField) else field_obj


def _reject_unindexable_mysql_key(
    index: ProteanIndex,
    entity_cls: typing.Any,
    width: int,
    unbounded: list[str],
    json_columns: list[str],
) -> None:
    """Raise ``IncorrectUsageError`` when InnoDB cannot index the measured key.

    InnoDB refuses a JSON column, a TEXT or BLOB column without a prefix length,
    and a key wider than its byte cap. The error names the first of these.
    """
    covered = ", ".join(index.fields)
    name = index.name or f"over {covered}"

    if json_columns:
        raise IncorrectUsageError(
            f"Index {name!r} on '{entity_cls.__name__}' covers "
            f"{', '.join(json_columns)}, which "
            f"{'map' if len(json_columns) > 1 else 'maps'} to MySQL's JSON "
            f"type. MySQL indexes a JSON column only through a generated "
            f"column on a JSON path, which Protean does not emit. Index a "
            f"scalar field instead."
        )

    if unbounded:
        remedy = _unbounded_key_remedy(
            unbounded,
            QueryNames(entity_cls),
            "Give {field} a max_length (e.g. max_length=255), or "
            "map it to a VARCHAR column.",
        )
        raise IncorrectUsageError(
            f"Index {name!r} on '{entity_cls.__name__}' covers "
            f"{', '.join(unbounded)}, which "
            f"{'map' if len(unbounded) > 1 else 'maps'} to a TEXT or BLOB "
            f"column. InnoDB cannot index either without a prefix length. "
            f"{remedy}"
        )

    if width > _MYSQL_MAX_INDEX_KEY_BYTES:
        raise IncorrectUsageError(
            f"Index {name!r} on '{entity_cls.__name__}' covers {covered}, "
            f"needing {width} bytes. InnoDB caps an index key at "
            f"{_MYSQL_MAX_INDEX_KEY_BYTES} bytes across every column in it, "
            f"which is {_MYSQL_MAX_INDEXED_VARCHAR} utf8mb4 characters if "
            f"the key is all string. Shorten the fields' max_length, or "
            f"index fewer of them."
        )


# Keyed by ``deprecate_large_types``. With ``True``, as on SQL Server 2012 and
# later, ``Text`` and ``LargeBinary`` compile to ``VARCHAR(max)`` and
# ``VARBINARY(max)``. With ``False`` they compile to ``TEXT`` and ``IMAGE``.
_MSSQL_DDL_DIALECTS = {flag: _SA_DIALECT_FACTORIES["mssql"]() for flag in (True, False)}
for _flag, _dialect in _MSSQL_DDL_DIALECTS.items():
    _dialect.deprecate_large_types = _flag

# Types SQL Server refuses as an index key column besides the ``(max)`` forms.
_MSSQL_UNINDEXABLE_TYPES = frozenset({"TEXT", "NTEXT", "IMAGE", "XML"})


def _is_unbounded_mssql_type(
    column_type: typing.Any, deprecate_large_types: bool = True
) -> bool:
    """Return whether SQL Server refuses ``column_type`` as an index key column.

    True for a ``max`` type, such as ``VARCHAR(max)``, ``NVARCHAR(max)`` or
    ``VARBINARY(max)``, and for ``TEXT``, ``NTEXT``, ``IMAGE`` and ``XML``.
    """
    if column_type is None:
        return False
    # Reading the compiled DDL covers custom-model types, ``TypeDecorator``
    # subclasses and explicit ``"max"`` lengths alike.
    try:
        ddl = str(
            column_type.compile(dialect=_MSSQL_DDL_DIALECTS[deprecate_large_types])
        ).upper()
    except CompileError:
        # A type the dialect cannot compile also fails at CREATE TABLE, which
        # reports it there. Refusing it here would break a model whose
        # table already exists.
        return False
    # The base type is the first token, ahead of a length or a ``COLLATE``.
    base_type = ddl.split("(")[0].split()[0] if ddl.strip() else ""
    return "(MAX)" in ddl or base_type in _MSSQL_UNINDEXABLE_TYPES


def _mssql_field_column_type(field_obj: typing.Any) -> typing.Any:
    """Return the column type ``_build_column`` gives ``field_obj`` on SQL Server.

    The date and time adjustments ``_build_column`` makes afterwards are left
    out, because they never change whether the type is bounded.

    Needs an active domain context when the field is an identifier or an
    association column that takes the domain's ``identity_type``.
    """
    resolved_type = _column_resolved_type(field_obj)
    sa_type_cls, type_args = _dialect_column_type(
        _field_mapping_for(field_obj),
        _column_type_field(field_obj),
        resolved_type,
        "mssql",
    )
    sa_type_cls = sa_type_cls or sa_types.String
    type_kwargs = _column_type_kwargs(field_obj, sa_type_cls, resolved_type, "mssql")
    return sa_type_cls(*type_args, **type_kwargs)


def _unbounded_mssql_key_fields(
    index: ProteanIndex,
    names: QueryNames,
    column_for: Callable[[str], typing.Any] | None,
    deprecate_large_types: bool,
) -> list[str]:
    """Return the names in ``index.fields`` whose column SQL Server cannot index."""
    unbounded: list[str] = []
    for field_name in dict.fromkeys(index.fields):
        if column_for is not None:
            column_type = getattr(column_for(field_name), "type", None)
        else:
            column_type = _mssql_field_column_type(_index_field(field_name, names))

        if _is_unbounded_mssql_type(column_type, deprecate_large_types):
            unbounded.append(field_name)
    return unbounded


def _check_mssql_index_key_columns(
    declared: typing.Any,
    entity_cls: typing.Any,
    column_for: Callable[[str], typing.Any] | None = None,
    deprecate_large_types: bool = True,
) -> None:
    """Reject a declared ``Index`` whose key columns include a type SQL Server cannot index.

    SQL Server refuses such an index at ``CREATE INDEX``. The check reads
    ``Index.fields`` only, because SQL Server accepts a ``max`` column in
    ``include=``.

    With ``column_for``, the check reads the model's columns. The offline
    renderer passes no ``column_for``, because its temporary table has no real
    column types. The check then derives each column type from the declared
    field.

    ``deprecate_large_types`` is the engine dialect's setting of that name. It
    decides whether ``Text`` and ``LargeBinary`` compile to ``max`` types or to
    ``TEXT`` and ``IMAGE``.

    Raises:
        IncorrectUsageError: A key column of a declared index has no bounded
            length on SQL Server.
    """
    names = QueryNames(entity_cls)
    for index in declared:
        if not isinstance(index, ProteanIndex):
            continue

        unbounded = _unbounded_mssql_key_fields(
            index, names, column_for, deprecate_large_types
        )
        if unbounded:
            _reject_unbounded_mssql_key(index, entity_cls, unbounded, names)


def _reject_unbounded_mssql_key(
    index: ProteanIndex,
    entity_cls: typing.Any,
    unbounded: list[str],
    names: QueryNames,
) -> None:
    """Raise ``IncorrectUsageError`` naming the unbounded key columns of ``index``."""
    name = index.name or f"over {', '.join(index.fields)}"
    # An association column holds the referenced aggregate's identity, which
    # the entity never declared, so a max_length remedy would not apply.
    references = [
        field_name
        for field_name in unbounded
        if type(names.resolve(field_name).field) is _ReferenceField
        and _column_resolved_type(names.resolve(field_name).field) is not bytes
    ]
    if references:
        remedy = (
            f"{', '.join(references)} "
            f"{'hold' if len(references) > 1 else 'holds'} the referenced "
            f"aggregate's string identity. Give that aggregate a 'uuid' or "
            f"integer identifier, or declare the column in a custom database "
            f"model."
        )
    else:
        remedy = _unbounded_key_remedy(
            unbounded,
            names,
            "Give {field} a max_length (e.g. max_length=255), or "
            "narrow the column in its custom database model.",
        )

    raise IncorrectUsageError(
        f"Index {name!r} on '{entity_cls.__name__}' covers "
        f"{', '.join(unbounded)}, which "
        f"{'map' if len(unbounded) > 1 else 'maps'} to a SQL Server max, "
        f"TEXT, NTEXT, IMAGE or XML column. SQL Server cannot use any of "
        f"these as an index key column. {remedy} A max or XML column may go "
        f"in include= instead. A TEXT, NTEXT or IMAGE column may not."
    )


def _build_sa_indexes(
    model_cls: typing.Any,
    entity_cls: typing.Any,
    dialect_name: str,
    deprecate_large_types: bool = True,
) -> tuple[list[SAIndex], list[RawIndex]]:
    """Translate an entity's ``Index`` declarations into SQLAlchemy constructs.

    Returns the SQLAlchemy ``Index`` objects to attach to the table, and the
    ``RawIndex`` declarations of ``model_cls``, whose DDL is emitted
    separately. A model that Protean generates carries no raw index.
    """
    raw_indexes = list(getattr(model_cls.meta_, "indexes", ()) or ())
    declared = getattr(entity_cls.meta_, "indexes", ()) or ()
    if not declared:
        return [], raw_indexes

    names = query_names(model_cls)

    def column_for(field_name: str) -> typing.Any:
        return getattr(model_cls, names.resolve(field_name).attribute)

    if dialect_name in _MYSQL_DIALECTS:
        _check_mysql_index_key_widths(declared, entity_cls, column_for)
    elif dialect_name == "mssql":
        _check_mssql_index_key_columns(
            declared, entity_cls, column_for, deprecate_large_types
        )

    sa_indexes = _make_sa_indexes(
        declared,
        column_for,
        names,
        model_cls.derive_schema_name(),
        dialect_name,
        entity_cls.__name__,
    )
    return sa_indexes, raw_indexes


def _database_type_for_dialect(dialect_name: str) -> str:
    """Return the provider database type that renders ``dialect_name``.

    MariaDB has no database type of its own, so it maps to ``mysql``.
    """
    return {
        "mysql": MysqlDatabase.database_type,
        "mariadb": MysqlDatabase.database_type,
        "mssql": MssqlDatabase.database_type,
        "postgresql": PostgresqlDatabase.database_type,
        "sqlite": SqliteDatabase.database_type,
    }[dialect_name]


def _index_ddl_table_name(entity_cls: typing.Any, model_cls: typing.Any) -> str:
    """Return the table that ``render_index_ddl`` names.

    ``model_cls`` is the registered database model, or ``None``.
    """
    if model_cls is not None:
        return str(model_cls.derive_schema_name())
    return str(entity_cls.meta_.schema_name or entity_cls.derive_schema_name())


def _index_field_names(declared: typing.Any, names: QueryNames) -> set[str]:
    """Return the domain name of every field the portable indexes use as a key, include or filter."""
    referenced: set[str] = set()
    for index in declared:
        if isinstance(index, ProteanIndex):
            referenced.update(index.fields)
            referenced.update(index.include)
            if index.where is not None:
                referenced.update(_q_field_names(index.where, names))
    return referenced


def _rendered_column_type(
    name: QueryName, model_cls: typing.Any, dialect_name: str
) -> sa_types.TypeEngine[typing.Any]:
    """Return the type that ``render_index_ddl`` writes a ``where=`` value in.

    ``model_cls`` is the registered database model, or ``None``.
    """
    field_obj: typing.Any = name.field
    if isinstance(field_obj, _ShadowField):
        field_obj = field_obj.field_obj
    if (
        dialect_name != "sqlite"
        or _column_resolved_type(field_obj) is not decimal.Decimal
    ):
        return sa_types.String()
    declared = None if model_cls is None else vars(model_cls).get(name.attribute)
    if _declares_column_type(declared, name.attribute):
        return typing.cast(
            sa_types.TypeEngine[typing.Any], _declared_column(declared).type
        )
    # A SQLite ``Decimal`` column holds text, so its value needs quotes.
    return _DecimalText()


def render_index_ddl(entity_cls: typing.Any, dialect_name: str) -> list[str]:
    """Render an entity's index declarations to ``CREATE INDEX`` DDL strings.

    Needs no database connection. On the MySQL, MariaDB and SQL Server
    dialects it needs an active domain context, because the type of an
    identifier or association column can follow the domain's
    ``identity_type``. ``write_index_ddl`` pushes one.

    In an active domain context, the function reads the database model
    registered for the dialect's database type, or a model registered with no
    database type. The model's ``schema_name`` names the table and the default
    index names, and each index names a renamed column by its stored name. The
    model's raw indexes whose dialect is exactly ``dialect_name`` follow the
    entity's portable indexes. The ``mariadb`` dialect reads the ``mysql``
    model and renders only its ``mariadb`` raw indexes. With no context, or no
    such model, the table name is the entity's schema name and no raw index is
    rendered.

    Returns:
        One statement per portable index of the entity, then one per raw index
        of the database model written for ``dialect_name``. An empty list when
        neither declares an index.

    Raises:
        IncorrectUsageError: ``dialect_name`` is not a member of
            :data:`~protean.core.index.RENDERED_INDEX_DIALECTS`, or, on MySQL
            and MariaDB, an index key is wider than InnoDB allows, or, on SQL
            Server, an index key column is a ``max`` type.
    """
    # Falling back to another dialect's compiler would emit that dialect's DDL
    # under the requested name, so an unknown dialect is refused.
    check_index_ddl_dialect(dialect_name)

    declared = getattr(entity_cls.meta_, "indexes", ()) or ()
    model_cls = _registered_database_model(
        entity_cls, _database_type_for_dialect(dialect_name)
    )
    raw_indexes = (
        getattr(model_cls.meta_, "indexes", ()) or () if model_cls is not None else ()
    )
    if not declared and not raw_indexes:
        return []

    # Same guards as the live model builder. Without them, the rendered DDL
    # fails only when someone applies it to the server.
    if dialect_name in _MYSQL_DIALECTS and not _owns_schema_through_a_custom_model(
        entity_cls, MysqlDatabase.database_type
    ):
        _check_mysql_index_key_widths(declared, entity_cls)
    elif dialect_name == "mssql" and not _owns_schema_through_a_custom_model(
        entity_cls, MssqlDatabase.database_type
    ):
        _check_mssql_index_key_columns(declared, entity_cls)

    names = QueryNames(entity_cls) if model_cls is None else query_names(model_cls)
    table_name = _index_ddl_table_name(entity_cls, model_cls)

    metadata = MetaData()
    columns = [
        Column(
            names.stored_name(field),
            _rendered_column_type(names.resolve(field), model_cls, dialect_name),
        )
        for field in _index_field_names(declared, names)
    ]
    table = Table(table_name, metadata, *columns)

    def column_for(field_name: str) -> typing.Any:
        return table.c[names.stored_name(field_name)]

    sa_indexes = _make_sa_indexes(
        declared,
        column_for,
        names,
        table_name,
        dialect_name,
        entity_cls.__name__,
    )

    # ``dialect_name`` is checked against the core constant above, and the
    # factory map covers every member of it, so this lookup always hits.
    dialect = _SA_DIALECT_FACTORIES[dialect_name]()

    statements = [
        str(CreateIndex(sa_index).compile(dialect=dialect)).strip()
        for sa_index in sa_indexes
    ]
    statements.extend(
        raw.ddl.strip() for raw in raw_indexes if raw.dialect == dialect_name
    )
    return statements


def _mysql_temporal_column_type(
    sa_type_cls: typing.Any,
    resolved_type: type | None,
    kwargs: dict[str, typing.Any],
) -> tuple[typing.Any, dict[str, typing.Any]] | None:
    """Return the microsecond-precision MySQL type of a date and time column.

    Returns ``None`` for any column that is not a ``datetime``, ``time`` or
    ``timedelta`` field. Updates ``kwargs`` in place.
    """
    if resolved_type is _datetime and sa_type_cls is sa_types.DateTime:
        kwargs["fsp"] = _MYSQL_DATETIME_FSP
        return mysql.DATETIME, kwargs
    if resolved_type is _time and sa_type_cls is sa_types.Time:
        kwargs["fsp"] = _MYSQL_DATETIME_FSP
        return mysql.TIME, kwargs
    if resolved_type is _timedelta and sa_type_cls is sa_types.Interval:
        kwargs["impl"] = mysql.DATETIME(fsp=_MYSQL_DATETIME_FSP)
        return _StoredInterval, kwargs
    return None


def _mysql_column_type(
    sa_type_cls: typing.Any,
    type_kwargs: dict[str, typing.Any],
    *,
    resolved_type: type | None,
    attribute_name: str,
    owner_name: str,
    is_key_column: bool,
    is_primary_key: bool,
) -> tuple[typing.Any, dict[str, typing.Any]]:
    """Adjust a mapped column type for MySQL and MariaDB.

    What differs from the other dialects:

    * ``DATETIME`` and ``TIME`` lose microseconds unless the column declares
      fractional seconds. MySQL rounds them and MariaDB truncates them. An ``Interval`` is stored in a ``DATETIME`` too.
    * MySQL cannot create a ``VARCHAR`` without a length, so a ``String`` field
      with no ``max_length`` becomes ``TEXT``. A ``TEXT`` column cannot be a
      primary key or carry a unique constraint without an index prefix length,
      so that combination raises instead, as does a ``VARCHAR`` past InnoDB's
      3072-byte key limit.
    * A ``JSON`` column is indexable only through a generated column on a JSON
      path, so a ``Dict`` or ``List`` used as a key column raises.
    * A ``PickleType`` or ``LargeBinary`` column is a BLOB, which has the same
      prefix-length problem as ``TEXT``, so a key column stored as one raises
      too.
    * A ``BLOB`` holds at most 65,535 bytes, so a ``bytes`` field becomes a
      ``LONGBLOB``.

    Returns the (possibly replaced) type class and its keyword arguments.
    """
    kwargs = dict(type_kwargs)

    temporal = _mysql_temporal_column_type(sa_type_cls, resolved_type, kwargs)
    if temporal is not None:
        return temporal

    if sa_type_cls is mysql.JSON and is_key_column:
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
            f"unique column holding JSON. MySQL indexes a JSON column only "
            f"through a generated column on a JSON path, which Protean does "
            f"not emit, so the constraint cannot be created."
        )

    # ``_field_mapping_for`` maps ``ValueObjectList(..., pickled=True)`` to
    # ``PickleType`` and a ``bytes`` field to ``LargeBinary``. MySQL stores
    # both as a BLOB. InnoDB cannot index a BLOB without a prefix length, and
    # a unique constraint on one fails at ``CREATE TABLE`` with error 1170.
    # ``_check_mysql_index_key_widths`` refuses a declared ``Index`` over one.
    # This check covers ``identifier`` and ``unique`` fields.
    if (
        is_key_column
        and isinstance(sa_type_cls, type)
        and issubclass(sa_type_cls, (sa_types.LargeBinary, sa_types.PickleType))
    ):
        if resolved_type is bytes:
            remedy = _bytes_key_remedy(is_primary_key)
        else:
            remedy = (
                "Drop the constraint, or store the value in a bounded String column."
            )
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
            f"unique column stored as a BLOB. InnoDB cannot index a BLOB "
            f"without a prefix length, so it cannot carry a key. {remedy}"
        )

    if sa_type_cls is sa_types.LargeBinary:
        return mysql.LONGBLOB, kwargs

    if sa_type_cls is not sa_types.String:
        return sa_type_cls, kwargs

    length = kwargs.get("length")

    if not length:
        if is_key_column:
            raise IncorrectUsageError(
                f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
                f"unique column with no max_length. MySQL cannot index a TEXT "
                f"column without a prefix length, so declare one "
                f"(e.g. max_length=255)."
            )
        # An unlengthed VARCHAR is a compile error on MySQL, and every other
        # provider accepts the field, so map it to TEXT rather than reject a
        # domain that works elsewhere.
        kwargs.pop("length", None)
        return sa_types.Text, kwargs

    if is_key_column and length > _MYSQL_MAX_INDEXED_VARCHAR:
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
            f"unique column with max_length={length}. InnoDB caps an index key "
            f"at 3072 bytes, which is {_MYSQL_MAX_INDEXED_VARCHAR} utf8mb4 "
            f"characters, so the column cannot be indexed in full. Reduce "
            f"max_length to {_MYSQL_MAX_INDEXED_VARCHAR} or below."
        )

    return sa_type_cls, kwargs


def _resolved_field_column_type(field_obj: ResolvedField) -> typing.Any:
    if field_obj.identifier:
        return _identifier_column_type(field_obj)
    python_type = _resolve_python_type(field_obj)
    if isinstance(python_type, type) and issubclass(python_type, BaseValueObject):
        return sa_types.PickleType
    if python_type is None:
        return sa_types.String
    # ``_PYTHON_TYPE_TO_SA`` leaves ``uuid.UUID`` out, so an ``ARRAY`` of UUIDs
    # keeps its ``String`` items.
    if python_type is uuid.UUID:
        return GUID
    return _PYTHON_TYPE_TO_SA.get(python_type, sa_types.String)


def _link_column_type(field_obj: _ReferenceField) -> typing.Any:
    # A link column holds the identity of the entity it points to, so it
    # takes that identifier's column type. A custom database model that
    # declares the target's identity column does not change it.
    target_id = _link_target_id_field(field_obj)
    if target_id is None:
        return _get_identity_type()
    return _resolved_field_column_type(target_id)


def _field_mapping_for(field_obj: typing.Any) -> typing.Any:
    """Return the SQLAlchemy type class for a field."""
    if isinstance(field_obj, ResolvedField):
        return _resolved_field_column_type(field_obj)

    field_cls = type(field_obj)
    if field_cls is _ReferenceField:
        return _link_column_type(field_obj)
    if field_cls is ValueObject:
        return sa_types.PickleType
    if field_cls is ValueObjectList:
        return sa_types.PickleType
    return sa_types.String


def _column_type_field(field_obj: typing.Any) -> typing.Any:
    """Return the field whose type, length, precision and scale a column takes.

    A link column takes them from the identifier of the entity it points to,
    once that entity is resolved. Any other column takes them from its own
    field. Key constraints always come from ``field_obj``.
    """
    if type(field_obj) is _ReferenceField:
        target_id = _link_target_id_field(field_obj)
        if target_id is not None:
            return target_id
    return field_obj


def _column_resolved_type(field_obj: typing.Any) -> type[typing.Any] | None:
    """Return the Python type the dialect checks read off a field."""
    field_obj = _column_type_field(field_obj)
    if isinstance(field_obj, ResolvedField):
        # ``_identifier_column_type`` stores an identifier of several types as
        # a string, so the dialect must not turn its first arm into JSON.
        if field_obj.identifier and _is_multi_type_union(field_obj._python_type):
            return str
        return _resolve_python_type(field_obj)
    elif isinstance(field_obj, ValueObjectList):
        return list
    else:
        return None


def _array_item_sa_type(python_type: typing.Any) -> typing.Any:
    # A datetime element is UTC-aware, so it needs the same UTC storage as a
    # scalar ``DateTime`` column.
    if python_type is _datetime:
        return UTCDateTime()
    # A collection binds each ``bytes`` item as base64 text.
    if python_type is bytes:
        return sa_types.String
    # An Enum item is stored as its member's value.
    python_type = enum_value_type(python_type) or python_type
    return _PYTHON_TYPE_TO_SA.get(python_type, sa_types.String)


def _union_arms(
    annotation: typing.Any, seen: tuple[typing.TypeAliasType, ...] = ()
) -> list[typing.Any]:
    """Return the arms of ``annotation``, with each union, plain alias and ``Annotated`` expanded.

    ``Literal[2] | None`` gives ``Literal[2]`` and ``NoneType``. Any other
    annotation is its own only arm. So is an alias with type arguments, an alias
    whose value does not evaluate, and an alias met again inside its own value.
    ``seen`` holds the aliases already expanded.
    """
    if isinstance(annotation, typing.TypeAliasType) and annotation not in seen:
        try:
            value = annotation.__value__
        except Exception:  # noqa: BLE001 - the value is user code, such as a name declared later
            return [annotation]
        return _union_arms(value, (*seen, annotation))
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return _union_arms(typing.get_args(annotation)[0], seen)
    if origin is types.UnionType or origin is typing.Union:
        return [
            inner
            for arm in typing.get_args(annotation)
            for inner in _union_arms(arm, seen)
        ]
    return [annotation]


def _choices_literal(content_type: typing.Any) -> typing.Any:
    """Return one ``Literal`` of every choice in ``content_type``, without ``None``.

    ``Literal[2] | Literal[10] | None`` gives ``Literal[2, 10]``. A type with an
    arm that is neither a ``Literal`` nor ``None``, or with no choice besides
    ``None``, gives ``None``.
    """
    arms = [arm for arm in _union_arms(content_type) if arm is not type(None)]
    if any(typing.get_origin(arm) is not typing.Literal for arm in arms):
        return None
    choices = tuple(
        choice for arm in arms for choice in typing.get_args(arm) if choice is not None
    )
    return typing.Literal[choices] if choices else None


def _postgresql_array_item_type(content_type: typing.Any, pickled: bool) -> typing.Any:
    """Return the SQLAlchemy type of one element in a PostgreSQL ``ARRAY`` column."""
    choices = _choices_literal(content_type)
    if choices is not None:
        return _array_item_sa_type(_literal_value_type(choices))
    # A column typed for the first arm of a union of several types would convert
    # or refuse the items of the other arms, so that union keeps ``String``.
    if not _is_multi_type_union(content_type):
        content_type = _union_column_arm(content_type)
    # A ``ValueObject`` content type is a field instance, so it needs its own
    # check beside the class check.
    _is_vo = isinstance(content_type, ValueObject) or (
        isinstance(content_type, type) and issubclass(content_type, BaseValueObject)
    )
    if _is_vo:
        if not pickled:
            return psql.JSON
        else:
            return sa_types.PickleType
    elif isinstance(content_type, FieldSpec):
        ct_type = content_type.python_type
        # ``Dict()`` resolves to ``dict | list``, so the first arm picks the type.
        origin = typing.get_origin(ct_type)
        if origin is types.UnionType or origin is typing.Union:
            ct_type = typing.get_args(ct_type)[0]
        return _array_item_sa_type(ct_type)
    elif content_type is not None and isinstance(content_type, type):
        return _array_item_sa_type(content_type)
    else:
        return sa_types.String


def _array_content_type(field_obj: typing.Any) -> typing.Any:
    """Return the item type of a list field as the column stores it, or ``None``."""
    if isinstance(field_obj, ResolvedField):
        return field_obj._stored_content_type
    return getattr(field_obj, "content_type", None)


def _is_json_list(field_obj: typing.Any) -> bool:
    """Return whether a list field takes a ``JSON`` column on PostgreSQL.

    A union whose column arm is a free-form list, such as
    ``list[Any] | dict[str, Any]``, takes one too. So does a list or a set whose
    serializer returns a dict or a list for each item.
    """
    return (
        is_free_form_list(field_obj)
        or holds_json_items(field_obj)
        or (
            isinstance(field_obj, ResolvedField)
            and is_free_form_list_type(_union_column_arm(field_obj._stored_type))
        )
    )


def _postgresql_column_type(
    sa_type_cls: typing.Any,
    field_obj: typing.Any,
    resolved_type: type[typing.Any] | None,
    pickled: bool,
) -> tuple[typing.Any, list[typing.Any]]:
    """Map a dict field to ``JSON`` and a list field to ``ARRAY`` on PostgreSQL.

    A free-form list, such as ``List()`` or ``list[Any]``, maps to ``JSON``. A
    union maps to ``JSON`` when its first non-``None`` arm is a free-form list,
    such as ``list[Any] | dict[str, Any]``. A list or a set whose serializer
    returns a dict or a list for each item maps to ``JSON``. A JSON item, such as
    a string, a number, a boolean, ``None``, a list or a dict, reads back as the
    same type.

    Returns the type class and its positional arguments.
    """
    type_args: list[typing.Any] = []
    if resolved_type is dict and not pickled:
        sa_type_cls = psql.JSON

    if resolved_type is list and not pickled and _is_json_list(field_obj):
        sa_type_cls = psql.JSON
    elif resolved_type is list and not pickled:
        sa_type_cls = psql.ARRAY

        content_type = _array_content_type(field_obj)
        if content_type:
            type_args.append(_postgresql_array_item_type(content_type, pickled))
        else:
            type_args.append(sa_types.Text)
    return sa_type_cls, type_args


def _mssql_column_type(
    sa_type_cls: typing.Any, resolved_type: type[typing.Any] | None, pickled: bool
) -> tuple[typing.Any, list[typing.Any]]:
    """Map a dict or list field to ``MSSQLJSON`` on SQL Server.

    Returns the type class and its positional arguments.
    """
    type_args: list[typing.Any] = []
    # SQL Server has no native JSON or array type.
    if resolved_type is dict and not pickled:
        sa_type_cls = MSSQLJSON
        type_args.append(None)  # A None length gives NVARCHAR(MAX).

    if resolved_type is list and not pickled:
        sa_type_cls = MSSQLJSON
        type_args.append(None)
    return sa_type_cls, type_args


def _dialect_column_type(
    sa_type_cls: typing.Any,
    field_obj: typing.Any,
    resolved_type: type[typing.Any] | None,
    dialect_name: str,
) -> tuple[typing.Any, list[typing.Any]]:
    """Upgrade a mapped type to the dialect's own type for dict and list fields.

    Returns the type class and its positional arguments.
    """
    pickled = getattr(field_obj, "pickled", False)
    if dialect_name == "postgresql":
        return _postgresql_column_type(sa_type_cls, field_obj, resolved_type, pickled)
    elif dialect_name == "mssql":
        return _mssql_column_type(sa_type_cls, resolved_type, pickled)
    # MySQL 8 has a JSON type and no array type, so a list is stored as JSON.
    # MSSQL stores a list the same way through ``MSSQLJSON``. MariaDB's ``JSON`` is an
    # alias for ``LONGTEXT`` with a CHECK constraint. Both round-trip a Python
    # list or dict through the engine's JSON serializer.
    elif (
        dialect_name in _MYSQL_DIALECTS
        and resolved_type in (dict, list)
        and not pickled
    ):
        sa_type_cls = mysql.JSON
    return sa_type_cls, []


def _column_type_kwargs(
    field_obj: typing.Any,
    sa_type_cls: typing.Any,
    resolved_type: type[typing.Any] | None,
    dialect_name: str,
) -> dict[str, typing.Any]:
    """Return the keyword arguments of a field's column type.

    These are a length, a precision and scale, or ``none_as_null`` for a list
    stored as ``JSON``.
    """
    type_kwargs: dict[str, typing.Any] = {}

    if (
        isinstance(sa_type_cls, type)
        and issubclass(sa_type_cls, sa_types.JSON)
        and resolved_type is list
    ):
        # ``isnull`` looks for SQL ``NULL``. Without this, ``None`` is stored as
        # the JSON value ``null`` and ``isnull=True`` matches no row.
        type_kwargs["none_as_null"] = True
    elif field_obj.identifier and sa_type_cls == sa_types.String:
        type_kwargs["length"] = _identifier_string_length(field_obj)
    elif (
        dialect_name in _MYSQL_DIALECTS
        and type(field_obj) is _ReferenceField
        and sa_type_cls is sa_types.String
    ):
        # An association column holds the referenced aggregate's
        # identity, so it takes that column's width. Without it
        # MySQL maps the foreign key to TEXT, which it cannot
        # index or join on, and the key-width guard then reports
        # a missing max_length on a column nobody declared.
        type_kwargs["length"] = _identifier_string_length(
            _link_target_id_field(field_obj)
        )
    elif (
        resolved_type is str
        and isinstance(field_obj, ResolvedField)
        and not field_obj.identifier
    ):
        # An identifier column takes its length in the first
        # branch, and an Integer or GUID identifier column
        # takes none, whatever the field's max_length.
        type_kwargs["length"] = field_obj.max_length
    elif resolved_type is decimal.Decimal and isinstance(
        type_field := _column_type_field(field_obj), ResolvedField
    ):
        # Without precision and scale, PostgreSQL's NUMERIC holds every digit.
        # ``_refuse_unsized_decimal`` covers MySQL, MariaDB and SQL Server, which
        # would round to a whole number.
        if type_field.precision is not None:
            type_kwargs["precision"] = type_field.precision
        if type_field.scale is not None:
            type_kwargs["scale"] = type_field.scale
    return type_kwargs


def _bytes_key_remedy(is_primary_key: bool) -> str:
    """Return the advice for a ``bytes`` key column with no length."""
    first = (
        "Use a str identifier with a max_length, or a generated identifier"
        if is_primary_key
        else "Drop the constraint"
    )
    return (
        f"{first}, or declare a VARBINARY(n) column for the field in a custom "
        f"database model."
    )


def _refuse_mssql_unbounded_key(
    sa_type_cls: typing.Any,
    type_kwargs: dict[str, typing.Any],
    col_args: dict[str, typing.Any],
    *,
    is_key_column: bool,
    attribute_name: str,
    owner_name: str,
    dialect_name: str,
) -> None:
    """Refuse a SQL Server key column mapped to ``VARBINARY(max)`` or an unsized ``VARCHAR``.

    Raises:
        IncorrectUsageError: The column is a primary key or unique, and holds
            ``bytes`` or a string with no ``max_length``.
    """
    if dialect_name != "mssql" or not is_key_column:
        return
    # SQL Server's own error, "invalid for use as a key column", names neither
    # the entity nor the remedy.
    if sa_type_cls is sa_types.LargeBinary:
        is_primary_key = bool(col_args.get("primary_key"))
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is mapped to a "
            f"VARBINARY(max) column and marked as "
            f"{'primary key' if is_primary_key else 'unique'}. SQL Server cannot "
            f"use a VARBINARY(max) column as a key. "
            f"{_bytes_key_remedy(is_primary_key)}"
        )
    if sa_type_cls == sa_types.String and not type_kwargs.get("length"):
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on "
            f"'{owner_name}' is mapped to a "
            f"VARCHAR column and marked as "
            f"{'primary key' if col_args.get('primary_key') else 'unique'}. "
            f"MSSQL requires an explicit max_length for "
            f"indexed/unique string columns "
            f"(e.g. max_length=255)."
        )


def _unsized_decimal_fix(type_field: ResolvedField, owner_cls: type) -> str:
    """Return the sentence that tells the author how to size a ``Decimal`` column."""
    name, owner = type_field.field_name, owner_cls.__name__
    if _is_multi_type_union(type_field._python_type):
        return (
            f"The field '{name}' of '{owner}' holds several types, so it takes "
            f"neither number. Declare the column's type in a custom database model."
        )
    if type_field._conversion is not None:
        return (
            f"The field '{name}' of '{owner}' has a serializer, so it takes "
            f"neither number. Declare the column's type in a custom database model."
        )
    if vars(owner_cls).get(FRAMEWORK_BUILT):
        return (
            f"value_object_from_entity() built '{owner}' and copies neither number. "
            f"Write that value object by hand, and declare both on its field "
            f"'{name}' (e.g. precision=19, scale=4)."
        )
    return (
        f"Declare both on the field '{name}' of '{owner}' (e.g. precision=19, scale=4)."
    )


def _loses_decimal_digits(
    field_obj: typing.Any, resolved_type: type[typing.Any] | None
) -> bool:
    """Return whether a field's column would drop the digits after a decimal point.

    A union takes its column from its first type, so ``str | Decimal`` gets a
    text column, which keeps every digit.
    """
    type_field = _column_type_field(field_obj)
    if resolved_type is decimal.Decimal:
        return type_field.precision is None or type_field.scale is None
    if not isinstance(type_field, ResolvedField):
        return False
    column_type = _field_mapping_for(field_obj)
    return (
        isinstance(column_type, type)
        and issubclass(column_type, sa_types.Integer)
        and holds_decimal(type_field._stored_type, in_items=False)
    )


def _refuse_unsized_decimal(
    field_obj: typing.Any,
    resolved_type: type[typing.Any] | None,
    *,
    attribute_name: str,
    entity_cls: type,
    owner_cls: type,
    dialect_name: str,
) -> None:
    """Refuse a field that holds ``Decimal`` where the database keeps only whole numbers.

    Raises:
        IncorrectUsageError: The database is MySQL, MariaDB or SQL Server, and
            the field that gives the column its type lacks ``precision`` or
            ``scale``, or is a union of several types with an integer column.
    """
    database = _DECIMAL_ROUNDING_DATABASES.get(dialect_name)
    if database is None or not _loses_decimal_digits(field_obj, resolved_type):
        return
    type_field = _column_type_field(field_obj)
    if type_field is not field_obj:
        # A link column takes its type from the identifier of its target.
        owner_cls = field_obj.reference.to_cls
    source = (
        ""
        if owner_cls is entity_cls and type_field.field_name == attribute_name
        else f", which takes its type from the field '{type_field.field_name}' "
        f"of '{owner_cls.__name__}',"
    )
    problem = (
        f"is a Decimal with no precision and scale. {database} would round its "
        f"value to a whole number."
        if resolved_type is decimal.Decimal
        else f"can hold a Decimal, and {database} would store it in an integer "
        f"column, which keeps no digits after the decimal point."
    )
    raise IncorrectUsageError(
        f"Field '{attribute_name}' on '{entity_cls.__name__}'{source} {problem} "
        f"{_unsized_decimal_fix(type_field, owner_cls)}"
    )


def _derived_column_type(
    field_obj: typing.Any,
    col_args: dict[str, typing.Any],
    attribute_name: str,
    entity_cls: typing.Any,
    dialect_name: str,
    owner_cls: type,
) -> typing.Any:
    """Return the column type ``dialect_name`` stores ``field_obj`` in.

    ``col_args`` holds the ``primary_key``, ``nullable`` and ``unique`` of the
    column. ``owner_cls`` is the class whose field ``field_obj`` is, declared or
    inherited, which an error names.

    Raises:
        IncorrectUsageError: The dialect cannot store the field as a key
            column, or would round a ``Decimal`` the field holds.
    """
    resolved_type = _column_resolved_type(field_obj)
    _refuse_unsized_decimal(
        field_obj,
        resolved_type,
        attribute_name=attribute_name,
        entity_cls=entity_cls,
        owner_cls=owner_cls,
        dialect_name=dialect_name,
    )

    sa_type_cls, type_args = _dialect_column_type(
        _field_mapping_for(field_obj),
        _column_type_field(field_obj),
        resolved_type,
        dialect_name,
    )

    if not sa_type_cls:
        sa_type_cls = sa_types.String

    type_kwargs = _column_type_kwargs(
        field_obj, sa_type_cls, resolved_type, dialect_name
    )
    if not col_args["nullable"]:
        # A required ``list[Any] | None`` takes a NOT NULL column and still
        # accepts ``None``. SQL ``NULL`` would fail the constraint, so the
        # column stores the JSON value ``null``.
        type_kwargs.pop("none_as_null", None)

    is_key_column = bool(col_args.get("primary_key") or col_args.get("unique"))

    _refuse_mssql_unbounded_key(
        sa_type_cls,
        type_kwargs,
        col_args,
        is_key_column=is_key_column,
        attribute_name=attribute_name,
        owner_name=entity_cls.__name__,
        dialect_name=dialect_name,
    )

    if dialect_name in _MYSQL_DIALECTS:
        sa_type_cls, type_kwargs = _mysql_column_type(
            sa_type_cls,
            type_kwargs,
            resolved_type=resolved_type,
            attribute_name=attribute_name,
            owner_name=entity_cls.__name__,
            is_key_column=is_key_column,
            is_primary_key=bool(col_args.get("primary_key")),
        )
    # SQL Server's DATETIME rounds to about 3 ms, so two
    # timestamps written microseconds apart can read back
    # equal. DATETIME2 defaults to 100 ns precision.
    elif (
        dialect_name == "mssql"
        and resolved_type is _datetime
        and sa_type_cls is sa_types.DateTime
    ):
        sa_type_cls = mssql.DATETIME2
    elif (
        dialect_name == "mssql"
        and resolved_type is _timedelta
        and sa_type_cls is sa_types.Interval
    ):
        sa_type_cls = _StoredInterval
        type_kwargs["impl"] = mssql.DATETIME2()  # type: ignore[no-untyped-call]
    elif (
        dialect_name == "sqlite"
        and resolved_type is decimal.Decimal
        and sa_type_cls is sa_types.Numeric
    ):
        sa_type_cls, type_kwargs = _DecimalText, {}

    return _with_utc_storage(
        sa_type_cls(*type_args, **type_kwargs),
        dialect_name=dialect_name,
        resolved_type=resolved_type,
    )


def _build_column(
    field_obj: typing.Any,
    attribute_name: str,
    entity_cls: typing.Any,
    dialect_name: str,
    required: bool,
    declared: Column[typing.Any] | None = None,
    owner_cls: type | None = None,
) -> Column[typing.Any]:
    """Build the ``Column`` that stores ``field_obj`` on ``dialect_name``.

    ``field_obj`` is the field itself, already unwrapped from any
    ``_ShadowField``, and ``attribute_name`` is the persisted attribute name.
    The column is NOT NULL when ``required`` is true or the field is the
    identifier. The type, ``nullable`` and ``unique`` that ``declared`` states
    replace the ones the field would give. ``owner_cls`` is the value object
    class of a value object column, and ``None`` for a field of ``entity_cls``.

    Raises:
        IncorrectUsageError: ``declared`` states no type, and the dialect
            cannot store the field as a key column, or would round a
            ``Decimal`` the field holds.
    """
    col_args: dict[str, typing.Any] = {
        "primary_key": field_obj.identifier,
        # PostgreSQL, MySQL and SQL Server store a primary key as NOT NULL.
        # SQLite accepts a NULL key unless the column says NOT NULL.
        "nullable": not required and not field_obj.identifier,
        "unique": field_obj.unique,
    }
    if field_obj.identifier:
        # Left to SQLAlchemy's default, an integer key becomes IDENTITY on SQL
        # Server, which rejects the value the domain supplies.
        col_args["autoincrement"] = False

    if declared is not None:
        if declared._user_defined_nullable is not NULL_UNSPECIFIED:
            col_args["nullable"] = declared.nullable
        if declared.unique is not None:
            col_args["unique"] = declared.unique
        if not isinstance(declared.type, sa_types.NullType):
            return Column(declared.type, **col_args)

    column_type = _derived_column_type(
        field_obj,
        col_args,
        attribute_name,
        entity_cls,
        dialect_name,
        owner_cls or entity_cls,
    )
    return Column(column_type, **col_args)


def _map_entity_columns(model_cls: typing.Any) -> None:
    """Set a ``Column`` on ``model_cls`` for every field of its entity.

    A field whose attribute ``model_cls`` already declares keeps that
    declaration. A declared ``Column`` that renames its attribute takes each
    trait it leaves out from the column the field would get.
    """
    entity_cls = model_cls.__dict__["meta_"].part_of
    dialect_name = model_cls.__dict__["engine"].dialect.name
    for field_obj in attributes(entity_cls).values():
        # ``attribute_name`` is ``None`` only on an unbound Field, and
        # ``attributes()`` returns only bound fields.
        attribute_name = field_obj.attribute_name or field_obj.field_name
        assert attribute_name is not None

        declared = model_cls.__dict__.get(attribute_name)
        if declared is not None and not _is_renaming_column(declared, attribute_name):
            continue

        required = field_obj.required
        owner_cls = None
        if isinstance(field_obj, _ShadowField):
            required = field_obj.stored_required
            owner_cls = embedded_value_object_cls(field_obj.owner)
            field_obj = field_obj.field_obj
        if declared is not None:
            declared = _declared_column(declared)
        column = _build_column(
            field_obj,
            attribute_name,
            entity_cls,
            dialect_name,
            required,
            declared,
            owner_cls,
        )
        if declared is None:
            setattr(model_cls, attribute_name, column)
        else:
            _fill_unstated_traits(declared, column)

    for field_name in unique_value_object_fields(entity_cls):
        # A unique key over the value object's own columns would let two values
        # with one ``NULL`` column pass, and MySQL takes no JSON column in it.
        digest = Column(sa_types.String(DIGEST_LENGTH), nullable=True, unique=True)
        setattr(model_cls, digest_column_name(field_name), digest)


def _declared_column(value: typing.Any) -> typing.Any:
    """Return the ``Column`` an ``orm.mapped_column()`` wraps, or ``value`` itself."""
    return value.column if isinstance(value, orm.MappedColumn) else value


def _is_renaming_column(value: typing.Any, attribute_name: str) -> bool:
    """Return whether ``value`` is a ``Column`` or ``orm.mapped_column()`` whose name differs from ``attribute_name``."""
    column = _declared_column(value)
    return isinstance(column, Column) and column.name not in (None, attribute_name)


def _declares_column_type(value: typing.Any, attribute_name: str) -> bool:
    """Return whether ``value`` is a declared column that takes no type from the field."""
    column = _declared_column(value)
    return isinstance(column, Column) and not (
        _is_renaming_column(value, attribute_name)
        and isinstance(column.type, sa_types.NullType)
    )


def _fill_unstated_traits(
    declared: Column[typing.Any], derived: Column[typing.Any]
) -> None:
    """Copy onto ``declared`` each trait of ``derived`` that ``declared`` leaves out.

    The traits are the type, with its length, NOT NULL and UNIQUE. A primary
    key on ``derived`` always makes ``declared`` a primary key.
    """
    if isinstance(declared.type, sa_types.NullType):
        declared.type = derived.type
    if declared._user_defined_nullable is NULL_UNSPECIFIED:
        declared.nullable = derived.nullable
    if declared.unique is None:
        declared.unique = derived.unique
    if derived.primary_key and not declared.primary_key:
        declared.primary_key = True
        declared.autoincrement = derived.autoincrement


class SqlalchemyModel(orm.DeclarativeBase, BaseDatabaseModel):
    """The base class of every SQLAlchemy database model.

    It satisfies `DatabaseModelPort` structurally. Subclassing the Port raises
    the metaclass conflict `TypeError`, because SQLAlchemy's declarative
    metaclass and the Protocol metaclass are unrelated.
    """

    # The class statement registers this class in no domain.
    __protean_framework_built__ = True

    @override
    def __init_subclass__(cls, **kwargs: typing.Any) -> None:
        if "meta_" in cls.__dict__:
            _map_entity_columns(cls)

        # The declarative mapper reads __table_args__ when
        # super().__init_subclass__() builds the Table, so this runs first.
        raw_indexes: list[RawIndex] = []
        raw_dialect = None
        if "meta_" in cls.__dict__:
            entity_cls = cls.__dict__["meta_"].part_of
            engine_dialect = cls.__dict__["engine"].dialect
            raw_dialect = engine_dialect.name
            # An unconnected SQL Server dialect holds ``None``, and sets
            # ``True`` on connect to SQL Server 2012 or later.
            sa_indexes, raw_indexes = _build_sa_indexes(
                cls,
                entity_cls,
                raw_dialect,
                getattr(engine_dialect, "deprecate_large_types", None) is not False,
            )
            table_kwargs = _mysql_table_kwargs(
                raw_dialect, cls.__dict__.get("_type_options") or {}
            )
            if sa_indexes or table_kwargs:
                cls.__table_args__ = _merge_table_args(
                    cls.__dict__.get("__table_args__"), sa_indexes, table_kwargs
                )

        # With a ``_version`` column the flush emits ``UPDATE ... WHERE
        # _version = :loaded`` and raises ``StaleDataError`` when a concurrent
        # commit already advanced the version. Protean sets the version value
        # in ``protean.infra.dao_write._validate_and_update_version``, so
        # ``version_id_generator`` is ``False``. The check then runs inside the
        # Unit of Work's transaction, as ADR-0013 and ADR-0027 describe.
        version_col = cls.__dict__.get("_version")
        if version_col is not None:
            cls.__mapper_args__ = {
                **cls.__dict__.get("__mapper_args__", {}),
                "version_id_col": version_col,
                "version_id_generator": False,
            }

        super().__init_subclass__(**kwargs)

        matching = [raw for raw in raw_indexes if raw.dialect == raw_dialect]

        # A generated key column has to join the table after the mapper is
        # built, so the entity never maps it.
        if "meta_" in cls.__dict__:
            _add_null_sort_indexes(cls, {raw.name for raw in matching if raw.name})

        for raw in matching:
            # ``DDL`` is declared without full annotations in SQLAlchemy,
            # so mypy reports the call as untyped.
            event.listen(
                cls.__table__,
                "after_create",
                DDL(raw.ddl),  # type: ignore[no-untyped-call]
            )
        if matching:
            # Migrations read them through ``_raw_indexes_of``:
            # ``op.create_table`` fires no ``after_create``, and the table's
            # ``indexes`` does not hold them.
            _raw_indexes_by_table[typing.cast("Table", cls.__table__)] = matching

    @orm.declared_attr.directive
    @override
    def __tablename__(cls) -> str:
        return cls.derive_schema_name()

    @classmethod
    @override
    def _declared_renames(cls, model_cls: type[BaseDatabaseModel]) -> dict[str, str]:
        """Read ``name = sa.Column("full_name")`` or ``orm.mapped_column("full_name")`` as a rename of ``name``.

        A ``Column`` with no name, such as ``sa.Column(sa.Text)``, declares a
        type and reports no rename.
        """
        return {
            name: _declared_column(value).name
            for name in declared_attribute_names(model_cls)
            if _is_renaming_column(value := vars(model_cls)[name], name)
        }

    @classmethod
    @override
    def _check_declarations(cls, model_cls: type[BaseDatabaseModel]) -> None:
        """Refuse a string attribute, the rename form of the memory and Elasticsearch models, and a second digest column.

        Raises:
            IncorrectUsageError: ``model_cls`` declares a string. The table
                would have no column for that attribute. Or it renames an
                attribute to the name of a unique value object field's digest
                column.
        """
        strings = string_renames(model_cls)
        if strings:
            name, stored = next(iter(sorted(strings.items())))
            raise IncorrectUsageError(
                f"Database Model `{model_cls.__name__}` declares "
                f'`{name} = "{stored}"`, which a SQLAlchemy model cannot '
                f'store. Rename the column with `{name} = sa.Column("{stored}")`.'
            )
        digests = {
            digest_column_name(field_name): field_name
            for field_name in unique_value_object_fields(model_cls.meta_.part_of)
        }
        for name, stored in sorted(cls._declared_renames(model_cls).items()):
            if stored in digests:
                raise IncorrectUsageError(
                    f"Database Model `{model_cls.__name__}` stores `{name}` under "
                    f"`{stored}`, the name of the database key of the unique value "
                    f"object field `{digests[stored]}`. Give `{name}` another "
                    f"stored name."
                )

    @classmethod
    @override
    def from_entity(cls, entity: typing.Any) -> "SqlalchemyModel":
        names = query_names(cls)
        columns = orm.class_mapper(cls).columns
        values = {}
        for stored, value in cls._entity_to_dict(entity).items():
            name = names.by_stored[stored]
            values[name.attribute] = _column_value(
                name.field, columns.get(name.attribute), value
            )
        for field_name, field_obj in unique_value_object_fields(
            cls.meta_.part_of
        ).items():
            values[digest_column_name(field_name)] = value_object_digest(
                field_obj, getattr(entity, field_name, None)
            )
        return cls(**values)

    @classmethod
    @override
    def _get_value(cls, item: typing.Any, key: str) -> typing.Any:
        # A claim and a raw query return ``Row`` objects, keyed by column name.
        if isinstance(item, Row):
            return item._mapping[key]
        return getattr(item, query_names(cls).by_stored[key].attribute)


def _column_value(
    field_obj: typing.Any, column: typing.Any, value: typing.Any
) -> typing.Any:
    """Return ``value`` in the form ``column`` stores, with a list or dict in its JSON form."""
    if isinstance(field_obj, _ShadowField):
        # Use the column's inner field because shadow fields cannot serialize.
        field_obj = field_obj.field_obj
    if _is_native_array(column):
        return value
    if (isinstance(field_obj, ValueObjectList) and value) or (
        hasattr(field_obj, "as_dict") and isinstance(value, (list, tuple, dict))
    ):
        return field_obj.as_dict(_utc_items(value))
    return value


def _stored_values_differ(column: typing.Any, new: typing.Any, old: typing.Any) -> bool:
    """Return whether ``column`` of a unique value object has to be written.

    Python calls ``{"a": 1}`` and ``{"a": True}`` equal, and their digests differ.
    """
    containers = (dict, list, BaseValueObject)
    if (
        isinstance(new, containers)
        and isinstance(old, containers)
        and not _is_native_array(column)
    ):
        return unique_text(new) != unique_text(old)
    return bool(new != old)


# The key in a session's ``info`` dict under which ``SADAO.update`` keeps the
# stream and base version of each row it version-checked while ``occ_trace`` is
# active. ``SADatabase.new_session`` and ``SADatabase.get_session`` set it.
# ``SADatabase`` reads the rows to record the outcome of the commit.
_OCC_TRACE_ROWS = "protean_occ_trace_rows"

# The key under which ``SADAO.insert`` keeps the schema and model of each row
# the session's transaction inserted while ``occ_trace`` is active. An update to
# such a row is not checked against a stored version, so ``SADAO.update``
# records no base for it, as the memory session does for a record it created.
_OCC_TRACE_CREATED = "protean_occ_trace_created"


def _record_stale_conflict(rows: Mapping[str, int]) -> None:
    """Record ``conflicted`` for the row a ``StaleDataError`` names.

    SQLAlchemy does not say which row lost the race, so the record is made only
    when the session version-checked exactly one row.
    """
    if len(rows) == 1:
        ((stream, base),) = rows.items()
        occ_trace.record(
            stream=stream, base=base, outcome="conflicted", version_after=None
        )


class SADAO(
    DAOPort,
    RawQueryDAOPort,
    InsertIfAbsentPort,
    NativeClaimPort,
    ClaimCandidatesPort,
    BoundedDeletePort,
):
    """The DAO for SQLAlchemy databases.

    Args:
        provider: The database the DAO reads and writes.
        entity_cls: The entity or aggregate class it stores.
        database_model_cls: The model class that maps ``entity_cls`` to a table.
    """

    # ``SADatabase.dao_for`` passes an ``SADatabase`` and a
    # ``SqlalchemyModel`` subclass. The narrower annotations let the SQLAlchemy
    # engine, session and table attributes resolve.
    provider: "SADatabase"
    database_model_cls: type[SqlalchemyModel]

    # ``protean.infra.dao_write`` reads it before it looks up or writes a digest.
    _stores_unique_digests: ClassVar[bool] = True

    def __init__(
        self,
        provider: "SADatabase",
        entity_cls: type["BaseEntity"],
        database_model_cls: type[SqlalchemyModel],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = database_model_cls.derive_schema_name()

    @override
    def __repr__(self) -> str:
        return f"SQLAlchemyDAO <{self.entity_cls.__name__}>"

    def _build_filters(
        self, criteria: Q, model: typing.Any = None, *, as_key: bool = False
    ) -> typing.Any:
        """Build a SQLAlchemy filter expression from ``criteria``.

        ``model`` is the mapped class (or an ``orm.aliased`` copy of it) whose
        columns the filters read. It defaults to the DAO's own model. The
        ``hold_back`` queries pass an alias to filter a second copy of the
        table. With ``as_key``, an ``exact`` filter compares two values as a
        unique index does.
        """
        model = self.database_model_cls if model is None else model
        func = and_ if criteria.connector == criteria.AND else or_
        params = []
        for child in criteria.children:
            if isinstance(child, Q):
                # A negated node negates a nested node as a whole.
                nested = self._build_filters(child, model, as_key=as_key)
                params.append(~nested if criteria.negated else nested)
            else:
                stripped_key, lookup_name = split_lookup_key(child[0])
                lookup = _sql_lookup(
                    self.provider, lookup_name, stripped_key, child[1], model
                )
                lookup.as_key = as_key
                if criteria.negated:
                    expression = lookup.as_expression()
                    assert expression is not None
                    params.append(~expression)
                else:
                    params.append(lookup.as_expression())

        if not params:
            return true()
        return func(*params)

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
        conn = typing.cast(Session, session)
        qs = conn.query(self.database_model_cls)

        # Large JSON columns stay out of the SELECT. SQLAlchemy always loads the
        # primary key as well.
        if fields is not None:
            cols = [_mapped_attribute(self.database_model_cls, f) for f in fields]
            qs = qs.options(orm.load_only(*cols))

        if criteria.children:
            qs = qs.filter(self._build_filters(criteria))

        order_cols = []
        for order_col in order_by:
            col = _mapped_attribute(
                self.database_model_cls, order_col.removeprefix("-")
            )
            order_cols.extend(
                self._order_clauses(col.expression, order_col.startswith("-"))
            )

        # PostgreSQL and SQLite return rows in an undefined order without ORDER
        # BY, and MSSQL refuses OFFSET and LIMIT without one.
        if not order_cols:
            entity_id_field = id_field(self.entity_cls)
            assert entity_id_field is not None
            assert entity_id_field.attribute_name is not None
            order_cols.append(
                getattr(self.database_model_cls, entity_id_field.attribute_name).asc()
            )

        qs = qs.order_by(*order_cols)
        qs = qs.limit(limit).offset(offset)

        try:
            items = qs.all()
            if with_total:
                # A flat ``SELECT COUNT(*)`` avoids the subquery that
                # ``Query.count()`` wraps around the query.
                count_q = conn.query(func.count()).select_from(self.database_model_cls)
                if criteria.children:
                    count_q = count_q.filter(self._build_filters(criteria))
                total = count_q.scalar() or 0
            else:
                total = len(items)
            result = ResultSet(offset=offset, limit=limit, total=total, items=items)
        except StaleDataError as exc:
            # ``autoflush`` emitted a pending version-guarded UPDATE before this
            # read, and a concurrent commit already advanced the version. That is
            # an optimistic-concurrency conflict, so surface it as
            # ``ExpectedVersionError`` for the version-retry path, matching
            # ``SADatabase.flush`` and the UnitOfWork commit.
            raise ExpectedVersionError(str(exc)) from None
        except Exception:
            logger.exception("repository.sqlalchemy.filter_failed")
            raise

        return result

    @override
    def insert(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        conn = typing.cast(Session, session)
        conn.add(model)
        if occ_trace.is_active() and _OCC_TRACE_ROWS in conn.info:
            # Keep the model, not its identifier: a write the savepoint rolls
            # back drops its own entry, which it finds by object.
            conn.info.setdefault(_OCC_TRACE_CREATED, []).append(
                (self.schema_name, model)
            )
        return model

    def _inserted_in_transaction(
        self, session: Session, identifier: typing.Any
    ) -> bool:
        """Return whether this transaction inserted the row with ``identifier``.

        The session records inserts only while ``occ_trace`` is active.
        """
        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None
        return any(
            schema_name == self.schema_name
            and getattr(model, entity_id_field.attribute_name) == identifier
            for schema_name, model in session.info.get(_OCC_TRACE_CREATED, ())
        )

    @override
    def insert_if_absent(self, session: SessionProtocol, model: typing.Any) -> bool:
        """Add ``model`` as a new row unless another row holds one of its unique keys.

        The database's unique index decides a race between two writers. The
        INSERT runs in a savepoint, so a rejected write rolls back only the
        savepoint, the rest of the transaction carries on, and this method
        returns ``False``.

        After a rejected write, this method looks for the row that holds the
        key. Under READ COMMITTED that read sees a row another transaction has
        just committed. PostgreSQL and SQL Server run at READ COMMITTED by
        default, and the MySQL provider sets it. Under REPEATABLE READ or
        SERIALIZABLE the read may not see the row, and the ``IntegrityError``
        is raised.

        Raises:
            IntegrityError: The database rejected the write, and this
                transaction sees no other row that holds the unique key.
        """
        return self._write_in_savepoint(
            typing.cast(Session, session),
            functools.partial(self.insert, session, model),
            model,
        )

    @override
    def update_if_absent(
        self,
        session: SessionProtocol,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> bool:
        """Write ``model`` over its stored row unless another row holds a unique key.

        The unique index, the savepoint and the isolation level work as
        :meth:`insert_if_absent` describes.

        Raises:
            IntegrityError: The database rejected the write, and this
                transaction sees no other row that holds the unique key.
            ObjectNotFoundError: No row has the model's identifier.
            ExpectedVersionError: The stored version differs from
                ``expected_version``.
        """
        write = functools.partial(
            self.update, session, model, expected_version=expected_version
        )
        return self._write_in_savepoint(typing.cast(Session, session), write, model)

    def _write_in_savepoint(
        self, session: Session, write: Callable[[], typing.Any], model: typing.Any
    ) -> bool:
        """Run ``write`` and flush it inside a savepoint.

        Returns ``False`` when the database rejects the write and another row
        holds a unique key of ``model``.
        """
        self._prepare_savepoint(session)
        try:
            with session.begin_nested():
                write()
                # Run the statement now, inside the savepoint, so a rejection
                # rolls back the savepoint and not the whole transaction.
                self.provider.flush(session)
        except IntegrityError:
            self._forget_created(session, [model])
            if not self._unique_key_held(session, model):
                raise
            return False
        return True

    @override
    def _insert_all_in_savepoint(
        self, session: SessionProtocol, models: Sequence[typing.Any]
    ) -> bool:
        """Add ``models`` as new rows and flush them inside one savepoint.

        Returns ``False`` when a unique index or another constraint rejects a
        row. The savepoint has then rolled back every row, and the caller
        decides row by row. Any other database error is raised.
        """
        conn = typing.cast(Session, session)
        self._prepare_savepoint(conn)
        try:
            with conn.begin_nested():
                for model in models:
                    self.insert(conn, model)
                self.provider.flush(conn)
        except IntegrityError:
            self._forget_created(conn, models)
            return False
        return True

    def _prepare_savepoint(self, session: Session) -> None:
        """Open the SQLite transaction and flush pending writes before a savepoint."""
        self._begin_sqlite_transaction(session)
        # ``begin_nested`` flushes pending writes before it opens the
        # savepoint. Flush them here, so an error in an earlier write is
        # raised as it is and not taken for a key collision in the savepoint.
        self.provider.flush(session)

    def _forget_created(self, session: Session, models: Sequence[typing.Any]) -> None:
        """Drop ``models`` from the rows ``occ_trace`` records as created."""
        # The savepoint rolled back the inserts, so these models are no longer
        # rows this transaction inserted, and updates to their keys are
        # version-checked.
        created = session.info.get(_OCC_TRACE_CREATED)
        if created:
            created[:] = [
                entry
                for entry in created
                if not any(entry[1] is model for model in models)
            ]

    @override
    def _unique_key_held(self, session: SessionProtocol, model: typing.Any) -> bool:
        criteria = _unique_key_criteria(self.entity_cls, self.database_model_cls, model)
        if criteria is None:
            return False
        stored = query_names(self.database_model_cls).stored_criteria(criteria)
        query = typing.cast(Session, session).query(func.count())
        held = query.select_from(self.database_model_cls).filter(
            self._build_filters(stored, as_key=True)
        )
        return bool(held.scalar())

    def _unique_digest_held(
        self,
        session: SessionProtocol,
        field_name: str,
        digest: str | None,
        excludes: Q,
    ) -> bool:
        """Return whether a row that ``excludes`` does not match stores ``digest`` for ``field_name``."""
        model = self.database_model_cls
        query = typing.cast(Session, session).query(func.count()).select_from(model)
        query = query.filter(getattr(model, digest_column_name(field_name)) == digest)
        if excludes.children:
            query = query.filter(~self._build_filters(excludes))
        return bool(query.scalar())

    def _begin_sqlite_transaction(self, session: Session) -> None:
        """Open the transaction on a SQLite connection that has none yet."""
        if session.get_bind().dialect.name != "sqlite":
            return
        dbapi_connection = session.connection().connection.dbapi_connection
        # The ``sqlite3`` driver opens a transaction only at the first INSERT,
        # UPDATE or DELETE. A savepoint opened before that becomes the outer
        # transaction, and releasing it commits the row, so a later rollback
        # of the Unit of Work could not undo it.
        if dbapi_connection is not None and not getattr(
            dbapi_connection, "in_transaction", True
        ):
            dbapi_connection.execute("BEGIN")

    @override
    def update(
        self,
        session: SessionProtocol,
        model: typing.Any,
        *,
        expected_version: int | None = None,
    ) -> typing.Any:
        """Write the changed attributes of ``model`` to its stored row.

        The write is part of ``session``'s transaction, hidden from other
        connections until that commits and rolled back with it (see
        ADR-0027).

        Raises:
            ExpectedVersionError: The stored version differs from
                ``expected_version``. When a concurrent commit advances the
                version after this read, the error comes later instead:
                from ``SADatabase.flush`` or ``SADatabase.commit`` on a
                standalone write, or from the Unit of Work's commit.
        """
        conn = typing.cast(Session, session)

        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None
        id_attr = entity_id_field.attribute_name

        identifier = getattr(model, id_attr)
        db_item = conn.get(self.database_model_cls, identifier)

        if db_item is None:
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        if expected_version is not None:
            self._check_version(conn, db_item, identifier, expected_version)

        self._write_unique_value_objects(model, db_item)
        for attribute in attributes(self.entity_cls):
            if attribute != id_attr and getattr(model, attribute) != getattr(
                db_item, attribute
            ):
                setattr(db_item, attribute, getattr(model, attribute))

        return model

    def _write_unique_value_objects(
        self, model: typing.Any, db_item: typing.Any
    ) -> None:
        """Write the changed columns of each unique value object field, and its digest with them.

        An unchanged value keeps its digest, because the loaded value can hold
        less detail than the one the digest came from. A row with no digest gets
        one.
        """
        for field_name, field_obj in unique_value_object_fields(
            self.entity_cls
        ).items():
            changed = False
            for shadow in stored_columns(field_obj).values():
                attribute = shadow.attribute_name
                assert attribute is not None
                new = getattr(model, attribute)
                column = getattr(self.database_model_cls, attribute)
                if _stored_values_differ(column, new, getattr(db_item, attribute)):
                    setattr(db_item, attribute, new)
                    # The flush leaves out a value that Python calls equal to
                    # the stored one.
                    orm.attributes.flag_modified(db_item, attribute)
                    changed = True
            digest = digest_column_name(field_name)
            if changed or getattr(db_item, digest) is None:
                setattr(db_item, digest, getattr(model, digest))

    def _check_version(
        self,
        session: Session,
        db_item: typing.Any,
        identifier: typing.Any,
        expected_version: int,
    ) -> None:
        """Refuse an update whose stored row is not at ``expected_version``.

        While ``occ_trace`` is active and ``session`` came from
        ``SADatabase.new_session`` or ``SADatabase.get_session``, a refused
        update records ``conflicted``, and a passed check keeps the row's
        stream and base in ``session.info`` for ``SADatabase.commit`` to
        record the commit's outcome. A row the transaction inserted records
        nothing.

        Raises:
            ExpectedVersionError: The stored version differs from
                ``expected_version``.
        """
        stream = f"{self.schema_name}:{identifier}"
        stored_version = getattr(db_item, "_version", None)
        traced_rows: dict[str, int] | None = (
            session.info.get(_OCC_TRACE_ROWS) if occ_trace.is_active() else None
        )
        if stored_version != expected_version:
            if traced_rows is not None:
                # Raw conflict observation: the version this writer read as
                # its base, and the row's live version that no longer matches.
                occ_trace.record(
                    stream=stream,
                    base=expected_version,
                    outcome="conflicted",
                    version_after=stored_version,
                )
            raise ExpectedVersionError(
                f"Wrong expected version: {expected_version} "
                f"(Aggregate: {self.entity_cls.__name__}({identifier}), "
                f"Version: {stored_version})"
            )
        if traced_rows is not None and not self._inserted_in_transaction(
            session, identifier
        ):
            # The first base seen for a row is the one the commit advances.
            traced_rows.setdefault(stream, expected_version)

    @override
    def update_all(
        self, session: SessionProtocol, criteria: Q, values: Mapping[str, typing.Any]
    ) -> int:
        conn = typing.cast(Session, session)
        qs = conn.query(self.database_model_cls).filter(self._build_filters(criteria))
        # ``Query.update`` keys its values by mapped attribute.
        values_by_column: dict[typing.Any, typing.Any] = {}
        for stored, value in values.items():
            column = _mapped_attribute(self.database_model_cls, stored)
            values_by_column[column] = _update_value_for(column, value)
        try:
            updated_count: int = qs.update(values_by_column)
        except DatabaseError:
            logger.exception("repository.sqlalchemy.update_all_failed")
            raise

        return updated_count

    # Dialects that already sort NULL as the largest value (last ascending,
    # first descending), the order the memory adapter uses.
    _NULLS_LARGEST_DIALECTS = frozenset({"postgresql"})

    def _order_clauses(self, col: typing.Any, descending: bool) -> list[typing.Any]:
        """Return ``ORDER BY`` clauses that put NULL last ascending, first descending.

        SQLite, MySQL, MariaDB and SQL Server sort NULL as the smallest value.
        MySQL, MariaDB and SQL Server have no ``NULLS LAST``. On those dialects
        a nullable column gets a NULL-placement key as its first sort clause.
        The key is the column's generated key column when the table has one, as
        on MariaDB and SQL Server, and a ``CASE`` on ``IS NULL`` otherwise.
        """
        clauses = []
        if (
            col.nullable
            and self.provider._engine.dialect.name not in self._NULLS_LARGEST_DIALECTS
        ):
            table = typing.cast("Table", self.database_model_cls.__table__)
            is_null = _null_key_columns_by_table.get(table, {}).get(col.name)
            if is_null is None:
                is_null = _null_sort_key(col)
            clauses.append(is_null.desc() if descending else is_null)
        clauses.append(col.desc() if descending else col)
        return clauses

    def _bounded_id_select(
        self, criteria: Q, limit: int, order_by: str | Sequence[str] | None
    ) -> tuple[typing.Any, typing.Any, typing.Any]:
        """Return the table, its id column, and a select of up to ``limit`` ids.

        The select returns the identifiers matching ``criteria`` in
        ``order_by`` order. With no order, it sorts by identifier ascending, so
        the bounded set is deterministic. ``claim`` adds ``FOR UPDATE SKIP
        LOCKED`` under an ``UPDATE ... RETURNING``. ``delete_top`` wraps it in
        ``DELETE ... WHERE id IN (...)``.
        """
        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None
        assert entity_id_field.field_name is not None

        table = self.database_model_cls.__table__
        id_name = query_names(self.database_model_cls).stored_name(
            entity_id_field.field_name
        )
        id_col = table.c[id_name]

        order_cols = []
        for key in _order_keys(order_by):
            order_cols.extend(
                self._order_clauses(table.c[key.removeprefix("-")], key.startswith("-"))
            )
        if not order_cols:
            order_cols.append(id_col.asc())

        inner = select(id_col)
        if criteria.children:
            inner = inner.where(self._build_filters(criteria))
        inner = inner.order_by(*order_cols).limit(limit)
        return table, id_col, inner

    def _sorts_before(
        self, left: typing.Any, right: typing.Any, keys: Sequence[str]
    ) -> typing.Any:
        """Build the condition that row ``left`` sorts strictly before row ``right``.

        ``left`` and ``right`` are the mapped class or aliases of it. ``keys``
        set the order, and a ``-`` prefix sorts that key descending. NULL sorts
        as the largest value (last ascending, first descending), the same as
        :meth:`_order_clauses`.
        """
        table = self.database_model_cls.__table__
        before_clauses = []
        equal_so_far: list[typing.Any] = []
        for key in keys:
            name = key.removeprefix("-")
            descending = key.startswith("-")
            left_col = _mapped_attribute(left, name)
            right_col = _mapped_attribute(right, name)
            before = left_col > right_col if descending else left_col < right_col
            if table.c[name].nullable:
                if descending:
                    null_side = and_(left_col.is_(None), right_col.is_not(None))
                else:
                    null_side = and_(left_col.is_not(None), right_col.is_(None))
                before = or_(before, null_side)
                same = left_col.is_not_distinct_from(right_col)
            else:
                same = left_col == right_col
            before_clauses.append(and_(*equal_so_far, before))
            equal_so_far.append(same)
        return or_(*before_clauses)

    def _same_group(
        self, hold_back: HoldBack, row: typing.Any, other: typing.Any
    ) -> typing.Any:
        """Build the condition that ``row`` and ``other`` share a hold-back group.

        Both match ``applies``, the ``group_by`` columns are equal, and both
        match the same lane.
        """
        # Through the provider's exact lookup, so the comparison is as
        # case-sensitive as a ``Q`` filter (MSSQL's default collation is not).
        clauses = []
        for stored in hold_back.group_by:
            lookup = _sql_lookup(
                self.provider, "exact", stored, _mapped_attribute(row, stored), other
            )
            clauses.append(lookup.as_expression())
        clauses.append(self._build_filters(hold_back.applies, row))
        clauses.append(self._build_filters(hold_back.applies, other))
        if hold_back.lanes:
            clauses.append(
                or_(
                    *(
                        and_(
                            self._build_filters(lane, row),
                            self._build_filters(lane, other),
                        )
                        for lane in hold_back.lanes
                    )
                )
            )
        return and_(*clauses)

    def _blocks_candidate(
        self, hold_back: HoldBack, criteria: Q, order_by: Sequence[str]
    ) -> typing.Any:
        """Build the ``EXISTS`` test for an outer row that must stay held.

        The test looks for an earlier holding row in the outer row's group.
        That row fails ``criteria``, so this call cannot claim it. Or it sorts
        after the outer row in the claim order, so the claim reaches the outer
        row first. In both cases the outer row stays held.
        """
        model = self.database_model_cls
        earlier = orm.aliased(model, name="hold_back_earlier")
        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.field_name is not None
        claim_order = _order_keys(order_by) or [
            query_names(model).stored_name(entity_id_field.field_name)
        ]
        return (
            select(1)
            .select_from(earlier)
            .where(
                self._same_group(hold_back, model, earlier),
                self._build_filters(hold_back.holds, earlier),
                self._sorts_before(earlier, model, hold_back.order),
                ~and_(
                    self._build_filters(criteria, earlier),
                    self._sorts_before(earlier, model, claim_order),
                ),
            )
            .exists()
        )

    @override
    def claim_candidates(
        self,
        session: SessionProtocol,
        criteria: Q,
        limit: int,
        offset: int,
        order_by: Sequence[str],
        hold_back: HoldBack,
    ) -> list[typing.Any]:
        """Read a page of claim candidates with the native claim's hold-back filter.

        On SQLite, MySQL, MariaDB and SQL Server, the rows a held group keeps
        waiting never fill a page, so a halted key costs no extra reads. The
        portable claim checks each candidate again, because another worker can
        claim an earlier row between this read and the claim.
        """
        table, _, inner = self._bounded_id_select(criteria, limit, order_by)
        stmt = (
            inner.where(~self._blocks_candidate(hold_back, criteria, order_by))
            .with_only_columns(*table.c)
            .offset(offset)
        )

        candidates = []
        for row in typing.cast(Session, session).execute(stmt).all():
            entity = self.database_model_cls.to_entity(row)
            entity.state_.mark_retrieved()
            candidates.append(entity)
        return candidates

    @override
    def claim(
        self,
        session: SessionProtocol,
        criteria: Q,
        claim_fields: Mapping[str, typing.Any],
        limit: int,
        order_by: Sequence[str] = (),
        hold_back: HoldBack | None = None,
    ) -> "list[BaseEntity]":
        """Claim rows in one ``UPDATE ... RETURNING`` statement.

        The statement locks its rows with ``FOR UPDATE SKIP LOCKED``. It
        applies ``hold_back`` when one is given. On a table with a ``_version``
        column, the ``UPDATE`` advances it by one.

        Only PostgreSQL has both constructs. Only ``PostgresqlDatabase``
        declares ``NATIVE_CLAIM``, and every other dialect takes the portable
        claim. ADR-0013 shows the statement.

        Inside a Unit of Work, the statement and the load of its rows run in a
        savepoint. A row that an entity refuses then leaves every row unchanged
        when the caller catches the error and commits.
        """
        table, id_col, inner = self._bounded_id_select(criteria, limit, order_by)
        inner = inner.with_for_update(skip_locked=True, of=table)

        if hold_back is None:
            claimable = id_col.in_(inner.scalar_subquery())
        else:
            # The candidate filter keeps a held group's backlog out of the
            # ``LIMIT``, and the outer ``NOT EXISTS`` claims a grouped row only
            # when every earlier holding row of its group is in the locked set.
            # See ADR-0013, hold-back amendment.
            model = self.database_model_cls
            candidates = (
                inner.where(~self._blocks_candidate(hold_back, criteria, order_by))
                .cte("hold_back_candidates")
                .prefix_with("MATERIALIZED")
            )
            candidate_ids = select(candidates.c[id_col.name])

            outside = orm.aliased(model, name="hold_back_outside")
            held = (
                select(1)
                .select_from(outside)
                .where(
                    self._same_group(hold_back, model, outside),
                    self._build_filters(hold_back.holds, outside),
                    self._sorts_before(outside, model, hold_back.order),
                    _mapped_attribute(outside, id_col.name).not_in(candidate_ids),
                )
                .exists()
            )
            claimable = and_(id_col.in_(candidate_ids), ~held)

        values: dict[str, typing.Any] = {
            name: _update_value_for(table.c.get(name), value)
            for name, value in claim_fields.items()
        }
        if "_version" in table.c:
            values["_version"] = table.c._version + 1
        stmt = update(table).where(claimable).values(**values).returning(table)

        conn = typing.cast(Session, session)
        # A Unit of Work holds the scoped registry. The DAO rolls a standalone
        # session back on an error, so that claim stays one statement.
        in_uow = isinstance(session, orm.scoped_session)
        if in_uow:
            self._prepare_savepoint(conn)
        try:
            with conn.begin_nested() if in_uow else contextlib.nullcontext():
                rows = list(conn.execute(stmt).all())

                # ``RETURNING`` does not preserve the inner ``ORDER BY`` used to
                # select the top-N rows, so restore the requested order here.
                # Stable sorts from the last key to the first apply each key in its
                # own direction. The sort reads the column values, not the
                # entity's: an ``Auto`` id on an integer column is a ``str`` on the
                # entity, and ``"10"`` sorts before ``"2"``.
                for key in reversed(_order_keys(order_by)):
                    rows.sort(
                        key=functools.partial(
                            _null_aware_sort_key, key.removeprefix("-")
                        ),
                        reverse=key.startswith("-"),
                    )

                claimed = []
                for row in rows:
                    entity = self.database_model_cls.to_entity(row)
                    entity.state_.mark_retrieved()
                    claimed.append(entity)
        except DatabaseError:
            logger.exception("repository.sqlalchemy.claim_atomically_failed")
            raise

        # This method's return type names entities only. A DAO over a
        # projection returns projections here.
        return typing.cast("list[BaseEntity]", claimed)

    @override
    def delete(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        conn = typing.cast(Session, session)

        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None

        identifier = getattr(model, entity_id_field.attribute_name)
        db_item = conn.get(self.database_model_cls, identifier)

        if db_item is None:
            raise ObjectNotFoundError(
                f"`{self.entity_cls.__name__}` object with identifier {identifier} "
                f"does not exist."
            )

        conn.delete(db_item)

        return model

    @override
    def count(self, session: SessionProtocol, criteria: Q) -> int:
        conn = typing.cast(Session, session)
        try:
            qs = conn.query(func.count()).select_from(self.database_model_cls)
            if criteria.children:
                qs = qs.filter(self._build_filters(criteria))
            return qs.scalar() or 0
        except StaleDataError as exc:
            # See ``filter``: an autoflushed version-guarded UPDATE lost the
            # race, so report it as the optimistic-concurrency error.
            raise ExpectedVersionError(str(exc)) from None

    @override
    def delete_all(self, session: SessionProtocol, criteria: Q | None = None) -> int:
        conn = typing.cast(Session, session)

        del_count: int = 0
        if criteria:
            qs = conn.query(self.database_model_cls).filter(
                self._build_filters(criteria)
            )
        else:
            qs = conn.query(self.database_model_cls)

        try:
            del_count = qs.delete()
        except DatabaseError:
            logger.exception("repository.sqlalchemy.delete_all_failed")
            raise

        return del_count

    @override
    def delete_top(
        self,
        session: SessionProtocol,
        criteria: Q,
        limit: int,
        order_by: str | None = None,
    ) -> int:
        """Delete the rows in one ``DELETE`` over a bounded id sub-select.

        SQLAlchemy renders the inner ``LIMIT`` for each dialect: ``LIMIT`` on
        PostgreSQL and SQLite, and ``OFFSET/FETCH`` or ``TOP`` on SQL Server.
        MySQL and MariaDB reject a subquery that selects from the table being
        deleted. ``MysqlDatabase`` therefore does not declare ``BOUNDED_DELETE``
        and takes the portable delete.
        """
        table, id_col, inner = self._bounded_id_select(criteria, limit, order_by)
        stmt = delete(table).where(id_col.in_(inner.scalar_subquery()))

        try:
            # A DELETE runs as a cursor result, which carries ``rowcount``.
            result = typing.cast(
                CursorResult[typing.Any], typing.cast(Session, session).execute(stmt)
            )
            rowcount: int = result.rowcount or 0
            return rowcount
        except DatabaseError:
            logger.exception("repository.sqlalchemy.delete_top_failed")
            raise

    @override
    def raw(
        self, session: SessionProtocol, query: typing.Any, data: typing.Any = None
    ) -> ResultSet:
        """Run the SQL string ``query`` and return the rows as entities.

        The adapter binds the values in ``data`` to the query's named
        placeholders, such as ``:name``.

        Raises:
            IncorrectUsageError: ``data`` is neither ``None`` nor a mapping.
        """
        assert isinstance(query, str)
        if data is not None and not isinstance(data, Mapping):
            raise IncorrectUsageError(
                "`data` for a raw query must be a mapping of placeholder names "
                f"to values, not {type(data).__name__}"
            )

        try:
            results = typing.cast(Session, session).execute(
                text(query), dict(data or {})
            )

            entity_items = []
            for item in results:
                entity = self.database_model_cls.to_entity(item)
                entity.state_.mark_retrieved()
                entity_items.append(entity)

            result = ResultSet(
                offset=0,
                limit=len(entity_items),
                total=len(entity_items),
                items=entity_items,
            )
        except DatabaseError:
            logger.exception("repository.sqlalchemy.raw_query_failed")
            raise

        return result

    @override
    def has_table(self) -> bool:
        inspector = inspect(self.provider._engine)
        schema = self.provider._metadata.schema
        return inspector.has_table(self.schema_name, schema=schema)


def queue_pool_stats(engine: Engine) -> PoolStats | None:
    """Return the counters of ``engine``'s pool, or ``None`` without a ``QueuePool``."""
    # Only ``QueuePool`` keeps these counters. ``SingletonThreadPool`` has
    # an int ``size`` attribute, so calling ``size()`` on it would raise.
    pool = engine.pool
    if not isinstance(pool, QueuePool):
        return None
    return PoolStats(
        size=pool.size(),
        checked_out=pool.checkedout(),
        overflow=pool.overflow(),
        checked_in=pool.checkedin(),
    )


# The ``Table.info`` key that marks a table ``SADatabase._copy_tables`` copied in.
_COPIED_TABLE = "protean_copied_table"


class SADatabase(
    RegisterLookupMixin, RawQueryDatabasePort, SchemaMigrationDatabasePort
):
    """Base database adapter for the SQLAlchemy dialects."""

    # ``__init__`` sets these. The declarations let type checkers see the
    # engine and session state the DAO reads off the provider.
    _engine: Engine
    _metadata: MetaData
    _session_factory: sessionmaker[Session]
    _scoped_session_cls: scoped_session[Session]
    _database_model_classes: dict[str, type]
    _table_sources: list[Callable[[], Iterable[Table]]]
    _table_copy_lock: threading.Lock

    database_model_class = SqlalchemyModel

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        return DatabaseCapabilities.RELATIONAL | DatabaseCapabilities.SCHEMA_MIGRATIONS

    @override
    def schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
        """Return the Alembic schema migrator that keeps its history in ``directory``.

        Raises:
            ConfigurationError: Alembic is not installed. The message names the
                ``protean[<database>]`` extra that installs it.
        """
        try:
            from protean.adapters.database.schema_migrator.alembic_migrator import (  # noqa: PLC0415
                AlembicSchemaMigrator,
            )
        except ModuleNotFoundError as exc:
            # Only a missing Alembic maps to the extra. Any other missing module
            # is a different fault and propagates unchanged.
            if exc.name is None or exc.name.split(".")[0] != "alembic":
                raise
            raise ConfigurationError(
                f"Database '{self.name}' ({self.database_type}) needs Alembic for "
                f"schema migrations, and it cannot be imported ({exc}). Install "
                f'it with `pip install "{_alembic_extra(self.database_type)}"`.'
            ) from exc
        return AlembicSchemaMigrator(directory, self)

    @property
    @override
    def metadata(self) -> MetaData:
        """The SQLAlchemy ``MetaData`` holding every table this provider owns.

        It holds the table of every aggregate, entity and projection this
        provider owns, including Protean's ``outbox`` and ``processed_message``
        tables when the domain registers them for this provider. It holds no
        table for an event-sourced aggregate or its entities, a cache-backed
        projection, an abstract element, or an element assigned to another
        provider.

        It also holds the ``messages`` and ``snapshots`` tables of a SQL event
        store that shares this provider. A SQL event store with its own
        ``database_uri`` keeps its tables out of it.

        Reading it builds the table definitions without connecting to the
        database, so it is safe to call before any table exists and after
        ``domain.drop_database()``. Call it after ``domain.init()``.

        The returned object is the provider's own ``MetaData``, the one the
        model classes are bound to. Callers must not add or remove tables.

        Raises:
            ConfigurationError: An element table has the name of a table of the
                SQL event store that shares this provider.
        """
        for cls in self._owned_element_classes():
            self._register_table(cls)
        for source in self._table_sources:
            self._copy_tables(source())
        return self._metadata

    def _add_table_source(self, source: Callable[[], Iterable[Table]]) -> None:
        """Add ``source`` to the callables whose tables ``metadata`` lists.

        ``source`` returns ``Table`` objects bound to another ``MetaData``.
        Adding a source equal to one already added does nothing.
        """
        # A bound method is a new object on each attribute read, so the
        # membership test compares with ``==``, which matches the same method
        # of the same instance.
        if source not in self._table_sources:
            self._table_sources.append(source)

    def _copy_tables(self, tables: Iterable[Table]) -> None:
        """Copy each table not yet in ``self._metadata`` into it.

        Raises:
            ConfigurationError: An element table has the name of a table in
                ``tables``.
        """
        # Two threads that pass the key check together would both copy, and
        # the second ``to_metadata`` raises ``InvalidRequestError``.
        with self._table_copy_lock:
            for table in tables:
                present = self._metadata.tables.get(table.key)
                if present is None:
                    copy = table.to_metadata(self._metadata)
                    copy.info[_COPIED_TABLE] = True
                elif not present.info.get(_COPIED_TABLE):
                    raise ConfigurationError(
                        f"Database '{self.name}' holds an element table named "
                        f"'{table.key}', and the SQL event store that shares "
                        "this database has a table of the same name. Set another "
                        "`schema_name` on the element's database model."
                    )
                # A present copy stays: a second ``to_metadata`` of one table
                # into one ``MetaData`` emits an ``SAWarning``.

    def _owned_element_classes(self) -> list[type]:
        """Return every aggregate, entity and projection this provider owns.

        Reads the registry's raw element map, so Protean's internal aggregates
        (the per-provider outbox and ``processed_message``) are included.
        Abstract elements are left out: they are base classes and have no table.
        """
        elements = self.domain.registry._elements
        return [
            record.cls
            for element_type in ("AGGREGATE", "ENTITY", "PROJECTION")
            for record in elements.get(element_type, {}).values()
            if not record.cls.meta_.abstract
            and owns(self.domain, self.name, record.cls)
        ]

    def _register_table(self, element_cls: type) -> None:
        """Add the table of ``element_cls`` to ``self._metadata`` when it is missing."""
        # Reading ``_dao`` builds the model class, whose table joins
        # ``self._metadata`` on first construction.
        dao = self.domain.repository_for(element_cls)._dao
        table = getattr(dao.database_model_cls, "__table__", None)
        # The element's repository can resolve to a different provider instance,
        # one built outside ``domain.databases``. Its models carry no table or
        # are bound to another ``MetaData``. Those tables are not this
        # provider's to list.
        if not isinstance(table, Table) or table.metadata is not self._metadata:
            return
        if table.key in self._metadata.tables:
            return
        # A drop clears the metadata, and the cached model classes stay bound to
        # their tables. The next read puts each table back. It puts back the
        # same ``Table`` object, because the models and Alembic's comparison
        # use that object. ``MetaData.clear()`` also empties the
        # foreign-key and sequence registries, which ``_add_table`` does not
        # refill. Protean's model tables declare neither.
        self._metadata._add_table(table.name, table.schema, table)

    # Config keys that describe the provider rather than the SQLAlchemy engine.
    # Everything else in ``config`` is forwarded to ``create_engine`` as a
    # keyword argument, so a provider that adds a config key of its own has to
    # add it here too or ``create_engine`` rejects it.
    _NON_ENGINE_CONN_KEYS: ClassVar[frozenset[str]] = frozenset(
        {"provider", "database_uri", "schema", "managed", "null_sort_indexes"}
    )

    def _model_type_options(self) -> dict[str, typing.Any]:
        """Return the provider settings for column and index mapping.

        Every constructed model class holds them as ``_type_options``, and
        column and index mapping read them there.
        """
        return {"null_sort_indexes": self._null_sort_indexes}

    def _additional_engine_args(self) -> dict[str, typing.Any]:
        """Return the ``create_engine`` keyword arguments beyond the URL."""
        extra_args = self._get_database_specific_engine_args()

        extra_args.update(
            {
                key: value
                for key, value in self.config.items()
                if key not in self._NON_ENGINE_CONN_KEYS
            }
        )

        # SQLite uses SingletonThreadPool which does not support pool
        # configuration parameters like pool_size, max_overflow, or pool_recycle.
        uri = self.config.get("database_uri", "")
        if uri.startswith("sqlite"):
            for key in ("pool_size", "max_overflow", "pool_recycle"):
                extra_args.pop(key, None)

        return extra_args

    def _get_default_schema(self, database: str) -> str | None:
        try:
            return {
                PostgresqlDatabase.database_type: "public",
                MssqlDatabase.database_type: "dbo",
            }[database]
        except KeyError:
            return None

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, typing.Any]
    ) -> None:
        self.name = name
        self.domain = domain
        self.config = config

        self._null_sort_indexes = _null_sort_indexes_setting(name, config)

        self._engine = create_engine(
            self._engine_url(),
            json_serializer=_custom_json_dumps,
            **self._additional_engine_args(),
        )

        _install_query_timing(self._engine)

        schema = (
            self.config["schema"]
            if "schema" in self.config
            else self._get_default_schema(self.database_type)
        )

        self._metadata = MetaData(schema=schema)

        # Callables that return tables defined outside this provider, such as
        # a shared SQL event store's, which ``metadata`` copies in.
        self._table_sources = []
        self._table_copy_lock = threading.Lock()

        self._database_model_classes: dict[str, type] = {}

        # Cache the session factory and scoped session so they are created once
        # per provider, not on every get_session() call.
        kwargs = self._get_database_specific_session_args()
        self._session_factory = orm.sessionmaker(
            bind=self._engine, expire_on_commit=False, **kwargs
        )
        self._scoped_session_cls = orm.scoped_session(self._session_factory)

    def _engine_url(self) -> URL:
        return make_url(self.config["database_uri"])

    @abstractmethod
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        """Return the dialect's extra ``create_engine`` keyword arguments."""

    @abstractmethod
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Return the dialect's extra ``sessionmaker`` keyword arguments."""

    @override
    def get_session(self) -> typing.Any:
        """Return the scoped session registry with this thread's transaction open.

        It begins a transaction only when none is open. A second call inside
        one transaction returns the same transaction. The session records the
        rows its updates version-check, and `commit` and `flush` report their
        outcome to ``occ_trace``.
        """
        # ``is_active`` is ``True`` on a session that has not begun, so the
        # check asks the thread's session whether a transaction is open.
        session: Session = self._scoped_session_cls()
        session.info.setdefault(_OCC_TRACE_ROWS, {})
        if not session.in_transaction():
            session.begin()
        return self._scoped_session_cls

    @abstractmethod
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        """Run the dialect's connection statements on ``conn``.

        Return: None
        """

    @override
    def get_connection(self, session_cls: typing.Any = None) -> typing.Any:
        """Return a session from ``session_cls``, or from the scoped registry."""
        # ``get_session()`` would begin a transaction a raw read or a ``ping``
        # has no use for.
        if session_cls is None:
            session_cls = self._scoped_session_cls

        conn = session_cls()
        conn = self._execute_database_specific_connection_statements(conn)

        return conn

    @override
    def new_session(self) -> Session:
        """Return a new session with an open transaction.

        The session comes from the session factory, outside the scoped
        session registry. It shares no state with a session a Unit of Work
        holds, and it sees only committed data.
        """
        session: Session = self._execute_database_specific_connection_statements(
            self._session_factory()
        )
        session.info[_OCC_TRACE_ROWS] = {}
        if not session.is_active:
            session.begin()
        return session

    @override
    def commit(self, session: SessionProtocol) -> None:
        """Commit ``session``.

        While ``occ_trace`` is active, the commit records ``committed`` for each
        row the session version-checked.
        """
        conn = typing.cast(Session, session)
        rows: dict[str, int] = conn.info.pop(_OCC_TRACE_ROWS, {})
        conn.info.pop(_OCC_TRACE_CREATED, None)
        try:
            conn.commit()
        except StaleDataError as exc:
            _record_stale_conflict(rows)
            raise ExpectedVersionError(str(exc)) from None
        for stream, base in rows.items():
            occ_trace.record(
                stream=stream, base=base, outcome="committed", version_after=base + 1
            )

    @override
    def rollback(self, session: SessionProtocol) -> None:
        conn = typing.cast(Session, session)
        conn.info.pop(_OCC_TRACE_ROWS, None)
        conn.info.pop(_OCC_TRACE_CREATED, None)
        conn.rollback()

    @override
    def flush(self, session: SessionProtocol) -> None:
        """Run the pending writes inside the transaction, without committing.

        When it returns, the parent rows of pending child inserts exist.
        """
        # Protean emits no ``ForeignKey`` or ``relationship`` metadata for
        # ``Reference`` fields, so the ORM cannot order parent-before-child
        # inserts. Callers flush after a parent so databases that check foreign
        # keys immediately (MSSQL, MySQL/InnoDB) accept the child inserts.
        conn = typing.cast(Session, session)
        try:
            conn.flush()
        except StaleDataError as exc:
            # SQLAlchemy also raises ``StaleDataError`` for a delete whose row a
            # concurrent writer already removed, which is the same kind of
            # conflict.
            _record_stale_conflict(conn.info.get(_OCC_TRACE_ROWS, {}))
            raise ExpectedVersionError(str(exc)) from None

    @override
    def ping(self) -> bool:
        conn = None
        try:
            conn = self.get_connection()
            conn.execute(text("SELECT 1"))
            return True
        except DatabaseError:
            try:
                safe_uri = str(
                    make_url(self.config["database_uri"]).set(password="***")
                )
            # make_url raises ArgumentError for a malformed URI and ValueError
            # for a port that is not a number.
            except (ArgumentError, ValueError):
                safe_uri = "<unparseable>"
            logger.exception(
                "repository.sqlalchemy.connection_failed",
                extra={"database_uri": safe_uri},
            )
            return False
        finally:
            if conn is not None and not current_uow:
                conn.close()

    @override
    def clear(self) -> None:
        """Delete every row, after rolling back an active Unit of Work.

        Leaves the tables of a SQL event store that shares this provider. The
        store's own ``clear()`` empties them.
        """
        # A leaked Unit of Work can hold row locks from a flushed write. The
        # delete below would block on those locks. The rollback that frees them
        # would never run.
        if current_uow and current_uow.in_progress:
            current_uow.rollback()

        conn = self._engine.connect()
        try:
            transaction = conn.begin()

            if self.database_type == SqliteDatabase.database_type:
                conn.execute(text("PRAGMA foreign_keys = OFF;"))

            for table in self._metadata.sorted_tables:
                # The store's tables are in ``_metadata`` only after a read of
                # ``metadata``, so deleting their rows here would depend on
                # whether something read it first.
                if not table.info.get(_COPIED_TABLE):
                    conn.execute(table.delete())

            if self.database_type == SqliteDatabase.database_type:
                conn.execute(text("PRAGMA foreign_keys = ON;"))

            transaction.commit()
        finally:
            conn.close()

    @override
    def health(self) -> DatabaseHealth:
        """Return the health record with the engine's ``QueuePool`` counters.

        ``pool`` is ``None`` when the provider has no engine. It is also
        ``None`` when the engine's pool is not a ``QueuePool``, such as the
        ``SingletonThreadPool`` of an in-memory SQLite database.
        """
        return DatabaseHealth(pool=self._pool_stats())

    def _pool_stats(self) -> PoolStats | None:
        if not hasattr(self, "_engine") or self._engine is None:
            return None
        return queue_pool_stats(self._engine)

    @override
    def close(self) -> None:
        if hasattr(self, "_scoped_session_cls") and self._scoped_session_cls:
            self._scoped_session_cls.remove()
        if hasattr(self, "_engine") and self._engine:
            self._engine.dispose()

    @override
    def create_schema(self) -> None:
        metadata = self.metadata

        conn = self._engine.connect()
        try:
            transaction = conn.begin()
            metadata.create_all(conn)
            transaction.commit()
        finally:
            conn.close()

    @override
    def drop_schema(self) -> None:
        # Reading the property registers the tables. ``_metadata`` holds none
        # until something has read it or built the model classes.
        metadata = self.metadata

        conn = self._engine.connect()
        try:
            transaction = conn.begin()
            metadata.drop_all(conn)
            transaction.commit()
        finally:
            conn.close()

        metadata.clear()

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
        self, entity_cls: typing.Any, database_model_cls: typing.Any
    ) -> type:
        schema_name = database_model_cls.derive_schema_name()
        cache_key = _fully_qualified_name(entity_cls)

        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        # ``Domain.init()`` runs the same check, but an element registered
        # after it, or a domain that never calls it, reaches this point first.
        _refuse_unstorable_identity(entity_cls, self)
        _refuse_undigested_types(entity_cls)

        if issubclass(database_model_cls, SqlalchemyModel):
            # ``database_model_cls`` is typed ``Any``, and the ``issubclass``
            # guard proves it is a class at runtime.
            return typing.cast(type, database_model_cls)
        else:
            # SQLAlchemy assigns a ``Column``, or the one a ``MappedColumn``
            # wraps, to one table only, so the new class gets deep copies:
            # https://stackoverflow.com/a/62528033/1858466
            columns = copy.deepcopy(
                {
                    key: value
                    for key, value in vars(database_model_cls).items()
                    if isinstance(value, (Column, orm.MappedColumn))
                }
            )

            custom_attrs = {
                key: value
                for (key, value) in vars(database_model_cls).items()
                if key
                not in [
                    "Meta",
                    "__module__",
                    "__doc__",
                    "__weakref__",
                    "__annotations__",
                ]
                and not isinstance(value, (Column, orm.MappedColumn))
            }

            custom_attrs = {**custom_attrs, **columns}

            meta_ = Options(database_model_cls.meta_)
            meta_.part_of = entity_cls
            meta_.schema_name = (
                schema_name if meta_.schema_name is None else meta_.schema_name
            )

            custom_attrs.update(
                {
                    "meta_": meta_,
                    "engine": self._engine,
                    "metadata": self._metadata,
                    "_type_options": self._model_type_options(),
                    FRAMEWORK_BUILT: True,
                }
            )
            decorated_database_database_model_cls = type(
                database_model_cls.__name__,
                (SqlalchemyModel, database_model_cls),
                custom_attrs,
            )

            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: typing.Any) -> type:
        """Return the model class for ``entity_cls``, building it on first use."""
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)

        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            _refuse_unstorable_identity(entity_cls, self)
            _refuse_undigested_types(entity_cls)

            meta_ = Options()
            meta_.part_of = entity_cls
            # If schema_name is not provided, sqlalchemy can throw
            #   sqlalchemy.exc.InvalidRequestError: Class does not
            #   have a __table__ or __tablename__ specified and
            #   does not inherit from an existing table-mapped class
            meta_.schema_name = entity_cls.meta_.schema_name

            attrs = {
                "meta_": meta_,
                "engine": self._engine,
                "metadata": self._metadata,
                "_type_options": self._model_type_options(),
                FRAMEWORK_BUILT: True,
            }
            database_model_cls = type(
                entity_cls.__name__ + "Model", (SqlalchemyModel,), attrs
            )

            self._database_model_classes[cache_key] = database_model_cls

        return database_model_cls

    @override
    def dao_for(self, entity_cls: typing.Any, model_cls: typing.Any) -> "SADAO":
        return SADAO(self, entity_cls, model_cls)

    @override
    def raw(self, query: typing.Any, data: typing.Any = None) -> typing.Any:
        if data is None:
            data = {}
        assert isinstance(query, str)
        assert isinstance(data, dict)

        conn = self.get_connection()
        try:
            result = conn.execute(text(query), data)
            return result
        finally:
            if not current_uow:
                conn.close()


# The engine arguments a PostgreSQL engine starts from. The config overlays them.
POSTGRESQL_ENGINE_DEFAULTS: dict[str, typing.Any] = {
    "pool_size": 5,
    "max_overflow": 10,
    "pool_pre_ping": True,
    "pool_recycle": 1800,
}

# The PostgreSQL drivers the provider supports, each with the extra that installs
# it. A ``database_uri`` without a driver (``postgresql://``) takes the first one
# that imports, so psycopg 3 is the default and psycopg2 the fallback.
_POSTGRESQL_DRIVERS: dict[str, str] = {
    "psycopg": "protean[postgresql]",
    "psycopg2": "protean[postgresql-psycopg2]",
}


def _driver_import_error(module: str) -> ImportError | None:
    """Import ``module`` and return the ``ImportError``, or ``None`` on success.

    A driver can be installed and still fail to import: psycopg 3 without its
    binary package or a system ``libpq``, or pyodbc without unixODBC. An import
    catches that case, and a check for the installed package does not.
    """
    try:
        importlib.import_module(module)
    except ImportError as exc:
        return exc
    return None


def _postgresql_driver_import_error(driver: str) -> ImportError | None:
    return _driver_import_error(driver)


def resolve_postgresql_url(url: URL, name: str, kind: str = "Database") -> URL:
    """Return ``url`` with the PostgreSQL driver Protean uses for it.

    A URL that names a driver, or is for another backend, comes back as
    written. A ``postgresql://`` URL gets psycopg 3 when it imports and
    psycopg2 otherwise. ``kind`` and ``name`` start the error message, as in
    ``Database 'default' uses ...``.

    Raises:
        ConfigurationError: When the named driver, or both drivers for a URL
            without one, cannot be imported. The message names the extra that
            installs the driver.
    """
    owner = f"{kind} '{name}'"
    backend, _, driver = url.drivername.partition("+")

    # A URL for another backend, or naming a driver outside the supported
    # pair, goes to SQLAlchemy as written.
    if backend != "postgresql":
        return url

    if driver:
        if driver in _POSTGRESQL_DRIVERS:
            error = _postgresql_driver_import_error(driver)
            if error is not None:
                raise ConfigurationError(
                    f"{owner} uses a '{url.drivername}://' "
                    f"URL, but the '{driver}' driver cannot be imported "
                    f"({error}). Install it with "
                    f'`pip install "{_POSTGRESQL_DRIVERS[driver]}"`.'
                ) from error
        return url

    errors: dict[str, ImportError] = {}
    for candidate in _POSTGRESQL_DRIVERS:
        error = _postgresql_driver_import_error(candidate)
        if error is None:
            logger.info(
                "repository.postgresql.driver_selected",
                extra={"database": name, "driver": candidate},
            )
            return url.set(drivername=f"{url.drivername}+{candidate}")
        errors[candidate] = error

    raise ConfigurationError(
        f"{owner} uses a '{url.drivername}://' URL, and no "
        f"PostgreSQL driver can be imported "
        f"(psycopg: {errors['psycopg']}; psycopg2: {errors['psycopg2']}). "
        f'Install psycopg 3 with `pip install "{_POSTGRESQL_DRIVERS["psycopg"]}"`, '
        f'or psycopg2 with `pip install "{_POSTGRESQL_DRIVERS["psycopg2"]}"`.'
    )


class PostgresqlDatabase(SADatabase):
    """Database adapter for PostgreSQL, on psycopg 3 or psycopg2.

    A ``database_uri`` that names its driver (``postgresql+psycopg://`` or
    ``postgresql+psycopg2://``) uses that driver. One that does not
    (``postgresql://``) uses psycopg 3 when it imports and psycopg2 otherwise.
    Protean resolves the plain form itself because SQLAlchemy 2.0 reads it as
    psycopg2 and SQLAlchemy 2.1 as psycopg 3. A driver that is missing fails at
    ``domain.init()`` with the extra that installs it.
    """

    database_type = "postgresql"

    @override
    def _engine_url(self) -> URL:
        return resolve_postgresql_url(super()._engine_url(), self.name)

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        return (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.SCHEMA_MIGRATIONS
            | DatabaseCapabilities.NATIVE_JSON
            | DatabaseCapabilities.NATIVE_ARRAY
            | DatabaseCapabilities.NATIVE_CLAIM
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        return dict(POSTGRESQL_ENGINE_DEFAULTS)

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at the default read-committed level (not AUTOCOMMIT), and autoflush
        # lets a read see the UoW's own pending writes, deferred within that
        # transaction and rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        return conn


def _register_decimal_collation(
    dbapi_connection: typing.Any, connection_record: typing.Any
) -> None:
    """Give a new SQLite connection the collation of ``Decimal`` columns."""
    dbapi_connection.create_collation(DECIMAL_COLLATION, _compare_decimal_text)


class SqliteDatabase(SADatabase):
    """Database adapter for SQLite, on the ``sqlite3`` driver."""

    database_type = "sqlite"

    @override
    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, typing.Any]
    ) -> None:
        super().__init__(name, domain, config)
        event.listen(self._engine, "connect", _register_decimal_collation)

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        return (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.SCHEMA_MIGRATIONS
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        return {}

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        return {}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        conn.execute(text("PRAGMA case_sensitive_like = ON;"))

        return conn


def _alembic_extra(database: str) -> str:
    """Return the extra that installs Alembic for ``database``.

    Each SQLAlchemy database has an extra of the same name, and every one of them
    installs Alembic.
    """
    if database in {
        dialect.database_type
        for dialect in (
            PostgresqlDatabase,
            SqliteDatabase,
            MssqlDatabase,
            MysqlDatabase,
        )
    }:
        return f"protean[{database}]"
    return "alembic"


# The default driver of each provider that has one, with the extra that installs
# it.
_DEFAULT_DRIVER_EXTRAS: dict[str, str] = {
    "pymysql": "protean[mysql]",
    "pyodbc": "protean[mssql]",
}


def _require_default_driver(
    database: str,
    url: URL,
    backends: frozenset[str],
    driver: str,
    driverless_module: str,
) -> None:
    """Fail with the extra to install when ``url`` needs a driver that is missing.

    A URL naming ``driver`` is checked for ``driver``. A URL naming no driver is
    checked for ``driverless_module``, the module SQLAlchemy loads for it. A URL
    for another backend, or naming another driver, goes to SQLAlchemy as
    written, so an installed alternative driver keeps working.

    Callers skip this when ``config`` has a ``module``. SQLAlchemy uses that
    DBAPI module and never imports the URL's driver.
    """
    backend, plus, named = url.drivername.partition("+")
    if backend not in backends or (plus and named != driver):
        return

    extra = _DEFAULT_DRIVER_EXTRAS[driver]
    if plus or driverless_module == driver:
        error = _driver_import_error(driver)
        if error is not None:
            raise ConfigurationError(
                f"Database '{database}' uses a '{url.drivername}://' URL, but the "
                f"'{driver}' driver cannot be imported ({error}). Install it with "
                f'`pip install "{extra}"`.'
            ) from error
        return

    # SQLAlchemy reads a plain mysql:// as mysqlclient. Installing the extra
    # alone would not fix that URL, so the message also asks for the driver in it.
    error = _driver_import_error(driverless_module)
    if error is not None:
        raise ConfigurationError(
            f"Database '{database}' uses a '{url.drivername}://' URL, which "
            f"SQLAlchemy connects through '{driverless_module}', and it cannot be "
            f"imported ({error}). Write '{backend}+{driver}://' to use the "
            f"'{driver}' driver, and install it with "
            f'`pip install "{extra}"`.'
        ) from error


class MssqlDatabase(SADatabase):
    """Database adapter for SQL Server, on the pyodbc driver.

    A ``database_uri`` naming no driver (``mssql://``) or pyodbc
    (``mssql+pyodbc://``) fails at ``domain.init()`` with the extra that installs
    pyodbc when it cannot be imported. That includes pyodbc installed without the
    unixODBC system library. A URI naming another driver, or a ``config``
    with a ``module``, goes to SQLAlchemy as written.
    """

    database_type = "mssql"

    @override
    def _engine_url(self) -> URL:
        url = super()._engine_url()
        if self.config.get("module") is None:
            _require_default_driver(
                self.name, url, frozenset({"mssql"}), "pyodbc", "pyodbc"
            )
        return url

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        return (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.SCHEMA_MIGRATIONS
            | DatabaseCapabilities.NATIVE_JSON
            | DatabaseCapabilities.NATIVE_ARRAY
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        return {
            "pool_size": 5,
            "max_overflow": 10,
            "pool_pre_ping": True,
            "pool_recycle": 1800,
        }

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at the default read-committed level (not AUTOCOMMIT), and autoflush
        # lets a read see the UoW's own pending writes, deferred within that
        # transaction and rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        return conn


class MysqlDatabase(SADatabase):
    """Database adapter for MySQL and MariaDB, on the PyMySQL driver.

    One provider serves both servers, through a ``mysql+pymysql://`` or a
    ``mariadb+pymysql://`` URI.

    Beyond the shared config keys it reads ``collation``, the collation tables
    are created with and every string column inherits. Left unset, it is
    ``utf8mb4_0900_as_cs`` on MySQL and ``utf8mb4_uca1400_as_cs`` on MariaDB,
    so ``exact``, ``contains``, ``startswith`` and ``endswith`` match
    case-sensitively. The server default would make them case-insensitive.

    The charset is pinned to ``utf8mb4`` and is not configurable. A collation
    from another charset is rejected when the provider is constructed.

    A ``database_uri`` naming PyMySQL fails at ``domain.init()`` with the extra
    that installs it when PyMySQL cannot be imported. SQLAlchemy reads a URI
    naming no driver (``mysql://``) as mysqlclient, so that URI is checked for
    ``MySQLdb`` and the error asks for ``mysql+pymysql://`` and the extra. A URI
    naming another driver (``mysql+mysqldb://``) goes to SQLAlchemy as written.
    """

    database_type = "mysql"

    _NON_ENGINE_CONN_KEYS: ClassVar[frozenset[str]] = (
        SADatabase._NON_ENGINE_CONN_KEYS | {"collation"}
    )

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """Return the capabilities without ``NATIVE_ARRAY``.

        MySQL 8 has no array type, so a list column is stored as JSON.
        """
        return (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.SCHEMA_MIGRATIONS
            | DatabaseCapabilities.NATIVE_JSON
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    @property
    def charset(self) -> str:
        """The charset for the connection and for created tables.

        Pinned rather than configurable: a narrower charset cannot hold the
        4-byte characters Protean stores.
        """
        return _MYSQL_CHARSET

    _collation: str | None

    def __init__(
        self, name: str, domain: "Domain", config: Mapping[str, typing.Any]
    ) -> None:
        # Resolve the collation before the engine is built, so a bad one fails
        # at ``domain.init()`` naming the config key, not at the first
        # ``CREATE TABLE`` with MySQL's own message. ``None`` means "not
        # configured", and the default is chosen later, from the server.
        self._collation = self._resolve_collation(name, config)
        self._validate_connect_args(name, config)
        super().__init__(name, domain, config)

    @override
    def _engine_url(self) -> URL:
        url = super()._engine_url()
        if self.config.get("module") is None:
            _require_default_driver(
                self.name, url, _MYSQL_DIALECTS, "pymysql", "MySQLdb"
            )
        return url

    @staticmethod
    def _validate_connect_args(name: str, config: Mapping[str, typing.Any]) -> None:
        """Reject a ``connect_args`` that is not a table of driver arguments.

        ``_additional_engine_args`` reads it as ``dict(value or {})``. That
        turns ``False``, ``0`` and ``""`` into an empty mapping with no error. A
        truthy mistake raises out of ``dict()`` with the driver's own message.
        Users write a falsy value more often, when they mean to turn a setting
        off.
        """
        if "connect_args" not in config:
            return

        connect_args = config["connect_args"]
        if not isinstance(connect_args, dict):
            raise ConfigurationError(
                f"Database '{name}' sets connect_args={connect_args!r}. It must "
                f"be a table of driver connection arguments "
                f'(e.g. connect_args = {{ ssl_ca = "/path/ca.pem" }}), or be '
                f"left out."
            )

    @staticmethod
    def _resolve_collation(name: str, config: Mapping[str, typing.Any]) -> str | None:
        """Return the configured collation, checked against the pinned charset.

        Returns ``None`` when no collation is configured. MySQL and MariaDB spell
        the default differently, so the default comes from the live dialect.

        MySQL names a collation after the charset it belongs to, and rejects a
        mismatched pair at ``CREATE TABLE`` with "COLLATION ... is not valid for
        CHARACTER SET ...". This check's error names the config key instead.
        """
        if "collation" not in config:
            return None

        collation = config["collation"]
        # Absence, then type, then emptiness. A plain ``or`` here would let
        # ``False``, ``0`` and ``""`` fall through to the default, so a config
        # that is wrong in a falsy way would be accepted in silence while the
        # same mistake spelled truthily raised.
        if not isinstance(collation, str) or not collation.strip():
            raise ConfigurationError(
                f"Database '{name}' sets collation={collation!r}. It must be a "
                f"non-empty '{_MYSQL_CHARSET}_' collation name "
                f"(e.g. '{_MYSQL_DEFAULT_COLLATION}'), or be left out to take "
                f"the default."
            )
        if not collation.startswith(f"{_MYSQL_CHARSET}_"):
            raise ConfigurationError(
                f"Database '{name}' sets collation='{collation}', which does not "
                f"belong to the '{_MYSQL_CHARSET}' charset the MySQL provider "
                f"uses. Choose a '{_MYSQL_CHARSET}_' collation "
                f"(e.g. '{_MYSQL_DEFAULT_COLLATION}', or 'utf8mb4_bin' on "
                f"MariaDB before 10.10)."
            )
        return collation

    @property
    def collation(self) -> str:
        """The collation tables are created with, and every string column takes."""
        if self._collation is not None:
            return self._collation
        return self._default_collation()

    def _default_collation(self) -> str:
        """Return the default collation in the connected server's spelling.

        The default comes from the dialect. SQLAlchemy keeps ``dialect.name``
        as ``mysql`` for a ``mysql+pymysql://`` URI that points at a MariaDB
        server. It sets ``_is_mariadb`` once it has connected. A
        ``mariadb+pymysql://`` URI names the server from the start.
        """
        dialect = self._engine.dialect
        if dialect.name == "mariadb" or getattr(dialect, "_is_mariadb", False):
            return _MARIADB_DEFAULT_COLLATION
        return _MYSQL_DEFAULT_COLLATION

    @override
    def _model_type_options(self) -> dict[str, typing.Any]:
        return {**super()._model_type_options(), "collation": self.collation}

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        return {
            "pool_size": 5,
            "max_overflow": 10,
            "pool_pre_ping": True,
            "pool_recycle": 1800,
            # InnoDB defaults to REPEATABLE READ, under which a transaction keeps
            # reading the snapshot it opened with. ADR-0027 makes the Unit of Work
            # one real transaction and expects a read to see what other
            # transactions have committed, as PostgreSQL and SQL Server do at
            # their defaults.
            "isolation_level": "READ COMMITTED",
            # PyMySQL's default charset has varied across releases. The pinned
            # charset keeps 4-byte characters working with any driver and
            # server default. ``_additional_engine_args`` reasserts it after the
            # caller's own ``connect_args`` are merged in.
            "connect_args": {"charset": self.charset},
        }

    @override
    def _additional_engine_args(self) -> dict[str, typing.Any]:
        """Merge the caller's ``connect_args`` into the provider's, keeping ``charset``.

        The shared implementation overlays every unrecognised ``config`` key
        onto the defaults. A caller's ``connect_args`` would replace the
        provider's whole dict and drop ``charset``. 4-byte characters would then
        fail with no error. The caller's keys win on everything else.
        """
        extra_args = super()._additional_engine_args()
        connect_args = dict(extra_args.get("connect_args") or {})
        connect_args["charset"] = self.charset
        extra_args["connect_args"] = connect_args
        return extra_args

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at READ COMMITTED (not AUTOCOMMIT), and autoflush lets a read see
        # the UoW's own pending writes, deferred within that transaction and
        # rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        # Case sensitivity is a property of the column collation here, set at DDL
        # time, so there is no per-connection statement to run.
        return conn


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
    "any": "any",
    "overlap": "overlap",
}


class DefaultLookup(LookupPort):
    """The base SQLAlchemy lookup, which compares a model column with a value.

    Args:
        source: The stored column name, the left side of the comparison.
        target: The value, the right side of the comparison.
        database_model_cls: The model whose column ``source`` names.
    """

    # Whether ``exact`` compares two values as a unique index does.
    as_key = False

    def __init__(
        self,
        source: typing.Any,
        target: typing.Any,
        *,
        database_model_cls: type[DatabaseModelPort] | None = None,
    ) -> None:
        self.source, self.target = source, target
        self.database_model_cls = database_model_cls

    def process_source(self) -> typing.Any:
        """Return the model column ``source`` names."""
        return self._column()

    def _column(self) -> typing.Any:
        return _mapped_attribute(self.database_model_cls, self.source)

    def _shown_name(self) -> str:
        """Return the domain name of the source column, for an error message."""
        name = _query_name(self.database_model_cls, self.source)
        return str(self.source) if name is None else name.key

    def process_target(self) -> typing.Any:
        """Return the right side of the comparison.

        An ``F`` target resolves to the column it names, so it renders as a
        column-to-column predicate instead of a bind parameter. On a string
        column, a ``UUID`` target, alone or inside a list or tuple, binds as its
        hyphenated string.
        """
        if isinstance(self.target, F):
            return _mapped_attribute(self.database_model_cls, self.target.name)
        return _bind_value_for(
            self._column(),
            self.target,
            _dialect_of(self.database_model_cls),
        )

    def _source_type(self) -> typing.Any:
        """Return the type the source column has on the model's database."""
        return _database_type(
            self._column().type,
            _dialect_of(self.database_model_cls),
        )

    def _source_holds_collection(self) -> bool:
        """Return whether the source column is an array or JSON column."""
        return _holds_collection(
            self._column(),
            _dialect_of(self.database_model_cls),
        )

    def _leave_out_json_null(self, condition: typing.Any) -> typing.Any:
        """Return ``condition``, made unknown for a row that holds JSON ``null``.

        The row then matches neither the filter nor its negation, as a row that
        holds SQL ``NULL`` does. A column that stores ``None`` as SQL ``NULL``
        gets ``condition`` back unchanged.
        """
        source_type = self._source_type()
        if not isinstance(source_type, sa_types.JSON) or source_type.none_as_null:
            return condition
        column = self._column()
        holds_json_null = column == _ServerJSON(None, column)
        return or_(condition, and_(holds_json_null, _unknown()))

    def as_expression(self) -> typing.Any:
        """Return the SQLAlchemy expression for this comparison."""
        lookup_func = getattr(self.process_source(), operators[self.lookup_name])
        return lookup_func(self.process_target())

    def _refuse_list_on_json(self) -> None:
        """Raise ``NotImplementedError`` when ``source`` is a list or set field stored as JSON.

        Every SQL database except PostgreSQL stores a list or a set as JSON
        text, SQL Server included. An element lookup on that text would match a
        substring or fail, so it is refused.
        """
        name = _query_name(self.database_model_cls, self.source)
        field_obj: typing.Any = None if name is None else name.field
        if isinstance(field_obj, _ShadowField):
            field_obj = field_obj.field_obj
        column = self._column()
        if is_list_or_set_field(field_obj) and not isinstance(
            column.type, sa_types.ARRAY
        ):
            raise NotImplementedError(
                f"Lookup `{self.lookup_name}` on `{self._shown_name()}` is not supported: "
                f"this database stores a list or set field as JSON and cannot "
                f"filter it by item. Use the memory, PostgreSQL or Elasticsearch "
                f"adapter to filter by item."
            )


@SADatabase.register_lookup
class Exact(DefaultLookup):
    """An exact match."""

    lookup_name = "exact"

    @override
    def as_expression(self) -> typing.Any:
        condition = super().as_expression()
        return (
            self._leave_out_json_null(condition) if self._binds_value() else condition
        )

    def _binds_value(self) -> bool:
        """Return whether the target is a value, in place of ``None`` or SQL."""
        return (
            self.target is not None
            and not isinstance(self.target, F)
            and not _is_sql_expression(self.target)
        )


@SADatabase.register_lookup
class IExact(DefaultLookup):
    """A case-insensitive exact match."""

    lookup_name = "iexact"


@SADatabase.register_lookup
class Contains(DefaultLookup):
    """A case-sensitive substring match, or on an array column a match of every item."""

    lookup_name = "contains"

    @override
    def as_expression(self) -> typing.Any:
        self._refuse_list_on_json()
        return super().as_expression()


@SADatabase.register_lookup
class IContains(DefaultLookup):
    """A case-insensitive substring match."""

    lookup_name = "icontains"

    @override
    def process_target(self) -> typing.Any:
        """Return the target wrapped in ``%`` wildcards."""
        target = super().process_target()
        assert isinstance(target, str)
        return f"%{target}%"


@SADatabase.register_lookup
class Startswith(DefaultLookup):
    """Exact Contains Query."""

    lookup_name = "startswith"


@SADatabase.register_lookup
class Endswith(DefaultLookup):
    """Exact Contains Query."""

    lookup_name = "endswith"


@SADatabase.register_lookup
class GreaterThan(DefaultLookup):
    """A greater-than comparison."""

    lookup_name = "gt"


@SADatabase.register_lookup
class GreaterThanOrEqual(DefaultLookup):
    """A greater-than-or-equal comparison."""

    lookup_name = "gte"


@SADatabase.register_lookup
class LessThan(DefaultLookup):
    """A less-than comparison."""

    lookup_name = "lt"


@SADatabase.register_lookup
class LessThanOrEqual(DefaultLookup):
    """A less-than-or-equal comparison."""

    lookup_name = "lte"


@SADatabase.register_lookup
class In(DefaultLookup):
    """A match against any value in a list or tuple."""

    lookup_name = "in"

    @override
    def process_target(self) -> typing.Any:
        """Return the values to match.

        On a JSON or array column the list leaves out ``None``, because ``None``
        there matches no row.
        """
        assert isinstance(self.target, (list, tuple))
        target = super().process_target()
        if self._source_holds_collection():
            return [item for item in target if item is not None]
        return target

    @override
    def as_expression(self) -> typing.Any:
        if not self._source_holds_collection():
            return super().as_expression()
        column = self._column()
        values = self.process_target()
        condition = (
            self._matches_a_value(values) if values else _matches_no_value(column)
        )
        return self._leave_out_json_null(condition)

    def _matches_a_value(self, values: list[typing.Any]) -> typing.Any:
        """Compare a JSON or array column with a non-empty list of collections."""
        return self.process_source().in_(values)


def _unknown() -> typing.Any:
    # A bare ``NULL`` is no valid condition on SQL Server.
    return literal_column("1") == literal_column("NULL")


def _matches_no_value(column: typing.Any) -> typing.Any:
    """Return a condition that is unknown for a NULL row and false for any other.

    The condition matches no row. Its negation matches every row except a NULL
    one, as the negation of any other comparison does.
    """
    return and_(column.is_(None), _unknown())


def _is_sql_expression(value: typing.Any) -> bool:
    """Return whether ``value`` is SQL, such as a model attribute or a subquery."""
    return isinstance(value, ClauseElement) or hasattr(value, "__clause_element__")


def _has_json_text(value: typing.Any) -> bool:
    """Return whether JSON can write ``value``, which ``nan`` and an infinity prevent."""
    try:
        json.dumps(value, default=_default, allow_nan=False)
    except ValueError:
        return False
    return True


class _ServerJSON(FunctionElement[typing.Any]):
    """A bound JSON value, cast to ``JSON`` on MySQL and bound as is on any other database.

    MySQL never finds a ``JSON`` column equal to JSON text. MariaDB stores the
    column as text and has no ``JSON`` type to cast to.
    """

    inherit_cache = True

    def __init__(self, value: typing.Any, column: typing.Any) -> None:
        self.type = column.type
        super().__init__(literal(value, column.type))


class _JSONMembership(FunctionElement[bool]):
    """A match against any of several JSON values, as MySQL and MariaDB each write it.

    MySQL does not support ``IN`` on JSON values, so it takes ``comparisons``,
    the comparisons joined with ``OR``. MariaDB takes ``membership``, the
    ``IN`` condition.
    """

    inherit_cache = True
    type = sa_types.Boolean()

    def __init__(self, comparisons: typing.Any, membership: typing.Any) -> None:
        super().__init__(comparisons, membership)


def _runs_mariadb(compiler: SQLCompiler) -> bool:
    # A ``mysql://`` URI that points at a MariaDB server keeps the name ``mysql``.
    dialect = compiler.dialect
    return dialect.name != "mysql" or getattr(dialect, "is_mariadb", False)


@compiles(_JSONMembership)
def _compile_json_membership(
    element: _JSONMembership, compiler: SQLCompiler, **kw: typing.Any
) -> str:
    comparisons, membership = element.clauses
    condition = membership if _runs_mariadb(compiler) else comparisons
    # A negation applies to the whole condition, so it needs its parentheses.
    return f"({compiler.process(condition, **kw)})"


@compiles(_ServerJSON)
def _compile_json_value(
    element: _ServerJSON, compiler: SQLCompiler, **kw: typing.Any
) -> str:
    value = compiler.process(element.clauses, **kw)
    return value if _runs_mariadb(compiler) else f"CAST({value} AS JSON)"


@SADatabase.register_lookup
class Any(DefaultLookup):
    """A match when an array column holds the value."""

    lookup_name = "any"

    @override
    def as_expression(self) -> typing.Any:
        self._refuse_list_on_json()
        return super().as_expression()


@SADatabase.register_lookup
class Overlap(DefaultLookup):
    """A match when an array column shares an element with the value."""

    lookup_name = "overlap"

    @override
    def as_expression(self) -> typing.Any:
        self._refuse_list_on_json()
        return super().as_expression()


@SADatabase.register_lookup
class IsNull(DefaultLookup):
    """A NULL test.

    ``Q(field__isnull=True)`` emits ``field IS NULL``.
    ``Q(field__isnull=False)`` emits ``field IS NOT NULL``.
    """

    lookup_name = "isnull"

    @override
    def as_expression(self) -> typing.Any:
        source_col = self.process_source()
        return source_col.is_(None) if self.target else source_col.isnot(None)


@MysqlDatabase.register_lookup
class MySQLExact(Exact):
    """An exact match that compares a JSON column as JSON on MySQL."""

    lookup_name = "exact"

    @override
    def as_expression(self) -> typing.Any:
        if self._binds_json() and not _has_json_text(super().process_target()):
            return self._leave_out_json_null(_matches_no_value(self.process_source()))
        return super().as_expression()

    @override
    def process_target(self) -> typing.Any:
        """Return the right side of the comparison, with a JSON value cast."""
        target = super().process_target()
        if not self._binds_json():
            return target
        return _ServerJSON(target, self.process_source())

    def _binds_json(self) -> bool:
        """Return whether the comparison is between a JSON column and a bound value."""
        return self._binds_value() and isinstance(self._source_type(), sa_types.JSON)


@MysqlDatabase.register_lookup
class MySQLIn(In):
    """A match against any value in a list, compared as JSON on a MySQL JSON column."""

    lookup_name = "in"

    @override
    def process_target(self) -> typing.Any:
        """Return the values to match, without those a JSON column cannot store."""
        target = super().process_target()
        if self._source_holds_collection():
            return [item for item in target if _has_json_text(item)]
        return target

    @override
    def _matches_a_value(self, values: list[typing.Any]) -> typing.Any:
        column = self.process_source()
        return _JSONMembership(
            or_(*(column == _ServerJSON(value, column) for value in values)),
            column.in_(values),
        )


def _refuse_json_equality(lookup: DefaultLookup) -> None:
    """Raise ``NotImplementedError`` when ``lookup`` compares a PostgreSQL ``JSON`` column.

    PostgreSQL has an equality operator for ``JSONB`` and none for ``JSON``, alone
    or as the item type of an array.
    """
    column_type = lookup._source_type()
    if isinstance(column_type, sa_types.ARRAY):
        column_type = _database_type(
            column_type.item_type, _dialect_of(lookup.database_model_cls)
        )
    if isinstance(column_type, sa_types.JSON) and not isinstance(
        column_type, psql.JSONB
    ):
        raise NotImplementedError(
            f"Lookup `{lookup.lookup_name}` on `{lookup._shown_name()}` is not supported: "
            f"PostgreSQL stores `{lookup._shown_name()}` as `JSON`, which has no equality "
            f"operator."
        )


@PostgresqlDatabase.register_lookup
class PostgresqlExact(Exact):
    """An exact match that refuses any value but ``None`` on a PostgreSQL ``JSON`` column."""

    lookup_name = "exact"

    @override
    def as_expression(self) -> typing.Any:
        if self.target is not None:
            _refuse_json_equality(self)
        return super().as_expression()


@PostgresqlDatabase.register_lookup
class PostgresqlIn(In):
    """A match against any value in a list that refuses a ``JSON`` column on PostgreSQL."""

    lookup_name = "in"

    @override
    def as_expression(self) -> typing.Any:
        _refuse_json_equality(self)
        return super().as_expression()


class MSSQLStringLookupMixin:
    """A mixin that makes MSSQL string lookups case-sensitive."""

    if TYPE_CHECKING:
        # This mixin is only ever combined with ``DefaultLookup`` subclasses (see
        # the ``MSSQL*`` lookups below), which supply these attributes at
        # runtime. Declared here so the mixin's own methods type-check.
        database_model_cls: type[DatabaseModelPort] | None

        def _column(self) -> typing.Any: ...

    def _is_string_type(self, column: typing.Any) -> bool:
        """Return whether ``column`` has a string type, ``MSSQLJSON`` included."""
        if not hasattr(column, "type"):
            return False

        column_type = column.type

        string_types = (
            sa_types.String,
            sa_types.Text,
            sa_types.Unicode,
            sa_types.UnicodeText,
            mssql.NVARCHAR,
            mssql.VARCHAR,
            mssql.CHAR,
            mssql.NCHAR,
            mssql.TEXT,
            mssql.NTEXT,
        )

        # MSSQLJSON stores text, so the collation applies to it.
        dialect = _dialect_of(self.database_model_cls)
        if isinstance(_database_type(column_type, dialect), MSSQLJSON):
            return True

        return isinstance(column_type, string_types)

    def process_source(self) -> typing.Any:
        """Return the source column, with a case-sensitive collation on strings."""
        source_col = self._column()

        if self._is_string_type(source_col):
            return source_col.collate("Latin1_General_CS_AS")

        return source_col


def _declared_type(column: typing.Any, dialect: typing.Any) -> typing.Any:
    """Return the type or variant ``column`` declares for the database of ``dialect``.

    A ``TypeDecorator`` stays, where ``_database_type`` returns the type it wraps.
    """
    column_type = getattr(column, "type", None)
    if column_type is None or dialect is None:
        return column_type
    return column_type.dialect_impl(dialect)


def _compares_length(column: typing.Any, dialect: typing.Any) -> bool:
    """Return whether ``exact`` and ``in`` compare the length of ``column`` too.

    SQL Server ignores trailing zero bytes when it compares two binary values.
    A ``BINARY(n)`` column pads each value to ``n`` bytes, and a
    ``TypeDecorator`` can store a value of another length, so neither counts. A
    key column does not count either. Its unique index ignores trailing zero
    bytes, and the check for a stored duplicate has to match the index.
    """
    if not isinstance(
        _declared_type(column, dialect), (sa_types.LargeBinary, sa_types.VARBINARY)
    ):
        return False
    return not (
        getattr(column, "primary_key", False) or getattr(column, "unique", False)
    )


def _holds_binary(column: typing.Any, dialect: typing.Any) -> bool:
    """Return whether ``column`` is a binary column on the database of ``dialect``."""
    return isinstance(
        _database_type(getattr(column, "type", None), dialect),
        (sa_types.LargeBinary, sa_types.VARBINARY, sa_types.BINARY),
    )


# The longest value that pyodbc binds as ``VARBINARY``. It binds a longer one as
# ``IMAGE``, which SQL Server cannot compare.
_MSSQL_MAX_BOUND_VARBINARY = 8000


def _as_bytes(value: typing.Any) -> typing.Any:
    """Return a ``bytearray`` or ``memoryview`` as ``bytes``, and any other value as is."""
    return bytes(value) if isinstance(value, (bytearray, memoryview)) else value


def _mssql_comparable(
    column: typing.Any, value: typing.Any, dialect: typing.Any
) -> typing.Any:
    """Return ``value`` in a form that SQL Server compares with ``column``.

    On a binary column, a value that can bind as more than 8,000 bytes is
    converted to ``VARBINARY(max)``. It still binds through the column's type.
    """
    if value is None or _is_sql_expression(value) or not _holds_binary(column, dialect):
        return value
    # A ``TypeDecorator`` can bind more bytes than ``value`` has.
    if isinstance(_declared_type(column, dialect), TypeDecorator) or (
        isinstance(value, bytes) and len(value) > _MSSQL_MAX_BOUND_VARBINARY
    ):
        return func.convert(
            literal_column("VARBINARY(max)"), literal(value, column.type)
        )
    return value


def _mssql_has_length(column: typing.Any, length: int) -> typing.Any:
    """Return the condition that ``column`` holds ``length`` bytes."""
    # The length is written into the SQL, because SQL Server takes at most 2,100
    # parameters and an ``in`` list can hold a value of each length.
    return func.datalength(column) == literal_column(str(length))


@MssqlDatabase.register_lookup
class MSSQLExact(MSSQLStringLookupMixin, DefaultLookup):
    """A case-sensitive exact match on MSSQL."""

    lookup_name = "exact"

    @override
    def as_expression(self) -> typing.Any:
        source, target = self.process_source(), _as_bytes(self.process_target())
        dialect = _dialect_of(self.database_model_cls)
        condition = source == _mssql_comparable(source, target, dialect)
        if self.as_key or not _compares_length(source, dialect):
            return condition
        if isinstance(target, bytes):
            return and_(condition, _mssql_has_length(source, len(target)))
        if _is_sql_expression(target):
            return and_(condition, func.datalength(source) == func.datalength(target))
        return condition


@MssqlDatabase.register_lookup
class MSSQLIn(MSSQLStringLookupMixin, In):
    """A match against any value in a list, case-sensitive on a JSON column on MSSQL."""

    lookup_name = "in"

    @override
    def process_source(self) -> typing.Any:
        """Return the source column, with a case-sensitive collation on JSON text."""
        source_col = self._column()
        if isinstance(self._source_type(), MSSQLJSON):
            return super().process_source()
        return source_col

    @override
    def as_expression(self) -> typing.Any:
        source = self.process_source()
        dialect = _dialect_of(self.database_model_cls)
        if not _holds_binary(source, dialect):
            return super().as_expression()

        values = [_as_bytes(value) for value in self.process_target()]
        if not _compares_length(source, dialect):
            return source.in_(
                [_mssql_comparable(source, value, dialect) for value in values]
            )

        by_length: dict[int, list[typing.Any]] = {}
        others = []
        for value in values:
            if isinstance(value, bytes):
                by_length.setdefault(len(value), []).append(
                    _mssql_comparable(source, value, dialect)
                )
            else:
                others.append(value)
        conditions = [
            and_(source.in_(same_length), _mssql_has_length(source, length))
            for length, same_length in by_length.items()
        ]
        # ``None`` in the list makes a negated ``in`` match no row, as it does on
        # the other databases.
        if others or not conditions:
            conditions.append(source.in_(others))
        return or_(*conditions)


@MssqlDatabase.register_lookup
class MSSQLContains(MSSQLStringLookupMixin, DefaultLookup):
    """A case-sensitive substring match on MSSQL."""

    lookup_name = "contains"

    @override
    def as_expression(self) -> typing.Any:
        self._refuse_list_on_json()
        return self.process_source().contains(self.process_target())


@MssqlDatabase.register_lookup
class MSSQLStartswith(MSSQLStringLookupMixin, DefaultLookup):
    """A case-sensitive prefix match on MSSQL."""

    lookup_name = "startswith"

    @override
    def as_expression(self) -> typing.Any:
        return self.process_source().startswith(self.process_target())


@MssqlDatabase.register_lookup
class MSSQLEndswith(MSSQLStringLookupMixin, DefaultLookup):
    """A case-sensitive suffix match on MSSQL."""

    lookup_name = "endswith"

    @override
    def as_expression(self) -> typing.Any:
        return self.process_source().endswith(self.process_target())


def register_postgresql() -> None:
    """Register PostgreSQL provider with Protean if sqlalchemy is available."""
    try:
        import sqlalchemy  # noqa: F401, PLC0415

        databases.register(
            "postgresql",
            "protean.adapters.database.sqlalchemy.PostgresqlDatabase",
        )
        logger.debug("PostgreSQL provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"PostgreSQL provider not registered: sqlalchemy package not available ({e})"
        )


def register_sqlite() -> None:
    """Register SQLite provider with Protean if sqlalchemy is available."""
    try:
        import sqlalchemy  # noqa: F401, PLC0415

        databases.register(
            "sqlite",
            "protean.adapters.database.sqlalchemy.SqliteDatabase",
        )
        logger.debug("SQLite provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"SQLite provider not registered: sqlalchemy package not available ({e})"
        )


def register_mysql() -> None:
    """Register MySQL provider with Protean if sqlalchemy is available."""
    try:
        import sqlalchemy  # noqa: F401, PLC0415

        databases.register(
            "mysql",
            "protean.adapters.database.sqlalchemy.MysqlDatabase",
        )
        logger.debug("MySQL provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"MySQL provider not registered: sqlalchemy package not available ({e})"
        )


def register_mssql() -> None:
    """Register MSSQL provider with Protean if sqlalchemy is available."""
    try:
        import sqlalchemy  # noqa: F401, PLC0415

        databases.register(
            "mssql",
            "protean.adapters.database.sqlalchemy.MssqlDatabase",
        )
        logger.debug("MSSQL provider registered successfully")
    except ImportError as e:
        logger.debug(
            f"MSSQL provider not registered: sqlalchemy package not available ({e})"
        )


# ``SADatabase`` is abstract, and mypy refuses an abstract class here, so each
# dialect provider is checked in its place.
_PORT_CHECK: type[DatabasePort] = PostgresqlDatabase
_PORT_CHECK = SqliteDatabase
_PORT_CHECK = MssqlDatabase
_PORT_CHECK = MysqlDatabase
_MODEL_PORT_CHECK: type[DatabaseModelPort] = SqlalchemyModel
_DAO_PORT_CHECK: type[DAOPort] = SADAO
