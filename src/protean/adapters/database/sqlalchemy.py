"""Module with repository implementation for SQLAlchemy"""

import copy
import decimal
import functools
import importlib
import json
import logging
import pathlib
import time
import types
import typing
import uuid
import weakref
from abc import abstractmethod
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC
from datetime import date as _date
from datetime import datetime as _datetime
from typing import TYPE_CHECKING, ClassVar

import sqlalchemy.dialects.postgresql as psql
from sqlalchemy import (
    DDL,
    Column,
    MetaData,
    Table,
    and_,
    case,
    create_engine,
    delete,
    event,
    func,
    inspect,
    or_,
    orm,
    select,
    text,
    true,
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
from sqlalchemy.exc import ArgumentError, DatabaseError, IntegrityError
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.pool import QueuePool
from sqlalchemy.schema import CreateIndex
from sqlalchemy.types import CHAR, TypeDecorator
from typing_extensions import override

from protean.core.database_model import BaseDatabaseModel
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
from protean.fields.association import Reference, _ReferenceField
from protean.fields.basic import ValueObjectList
from protean.fields.embedded import ValueObject, _ShadowField
from protean.fields.resolved import ResolvedField
from protean.fields.spec import _UNSET, FieldSpec
from protean.infra.dao_write import _unique_key_criteria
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
    BaseDatabase,
    DatabaseCapabilities,
    DatabaseHealth,
    DatabaseModelPort,
    DatabasePort,
    RawQueryDatabasePort,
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
from protean.utils.container import Options
from protean.utils.globals import _domain_context_stack, current_domain, current_uow
from protean.utils.logging import get_logging_config_value
from protean.utils.query import F, Q, split_lookup_key
from protean.utils.reflection import attributes, fields, id_field

if TYPE_CHECKING:
    from protean.core.entity import BaseEntity
    from protean.core.projection import BaseProjection
    from protean.domain import Domain

logging.getLogger("sqlalchemy").setLevel(logging.ERROR)


def _is_value_object_dict(field_obj: typing.Any, value: typing.Any) -> bool:
    """Whether ``value`` is a non-empty dict of value objects for ``field_obj``.

    A ``Dict(value_type=ValueObject(...))`` field is serialized to plain dicts
    before storage. An untyped dict, or a value-object shadow field (whose
    ``content_type`` is not a value object), fails this check and is stored
    as-is.
    """
    ct = getattr(field_obj, "content_type", None)
    return (
        isinstance(value, dict)
        and bool(value)
        and isinstance(ct, type)
        and issubclass(ct, BaseValueObject)
    )


logger = logging.getLogger(__name__)

# Dedicated child loggers for query instrumentation. The slow-query logger is
# separate so operators can route its WARNINGs independently from other
# repository errors. The general query logger stays at DEBUG for opt-in tracing.
slow_query_logger = logging.getLogger(__name__ + ".slow_query")
query_logger = logging.getLogger(__name__ + ".query")

# Key under which ``_install_query_timing`` stashes a ``perf_counter()`` start
# value on ``conn.info`` between the SQLAlchemy ``before_cursor_execute`` and
# ``after_cursor_execute`` events. Cursors run sequentially on a DBAPI
# connection, so a scalar is sufficient — no stack required.
_QUERY_START_KEY = "protean_query_start_time"


def _order_keys(order_by: str | Sequence[str] | None) -> list[str]:
    """Normalize a DAO ``order_by`` argument to a list of keys."""
    if not order_by:
        return []
    return [order_by] if isinstance(order_by, str) else list(order_by)


def _null_aware_sort_key(attr: str, entity: typing.Any) -> tuple[bool, typing.Any]:
    """Sort key that never compares ``None`` with a value: NULLs sort as the
    largest value, so last ascending and first descending, like PostgreSQL."""
    value = getattr(entity, attr)
    return (value is None, value)


def _truncate_statement(statement: str, max_chars: int) -> str:
    """Truncate a SQL statement for logging, appending ``...`` if cut."""
    if max_chars <= 0 or len(statement) <= max_chars:
        return statement
    return statement[:max_chars] + "..."


def _maybe_log_query(
    statement: str, parameters: typing.Any, duration_ms: float
) -> None:
    """Emit a DEBUG query event or a WARNING slow-query event based on threshold.

    Uses stdlib loggers so the ``ProteanCorrelationFilter`` installed on the
    root logger's handlers injects ``correlation_id`` / ``causation_id``
    onto the record. Parameters are passed through unchanged here — redaction
    is applied by the shared redaction filter/processor.
    """
    try:
        threshold_ms = float(get_logging_config_value("slow_query_threshold_ms", 100))
    except (TypeError, ValueError):
        threshold_ms = 100.0

    is_slow = duration_ms > threshold_ms

    # Fast path: when the query is not slow and DEBUG tracing is disabled for
    # the generic query logger (the common production case), skip truncation
    # and record construction entirely.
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
    """Attach SQLAlchemy engine events that measure query latency.

    Installed once per engine at provider construction time so listener setup
    does not appear on the hot path. ``conn.info`` holds the ``perf_counter``
    start value between the ``before_cursor_execute`` / ``after_cursor_execute``
    events.
    """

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
    """Platform-independent GUID type.

    Uses PostgreSQL's UUID type, otherwise uses
    CHAR(32), storing as stringified hex values.

    """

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
                # hexstring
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


class UTCDateTime(TypeDecorator[_datetime]):
    """A datetime column that holds UTC on a database with no offset storage.

    Wraps the dialect's own datetime type, or a plain ``DateTime`` when none
    is given, so the column DDL is unchanged. A bound value, whether written or
    compared in a filter, is converted to UTC and stored without an offset. A
    naive value is read as UTC. A loaded value is returned UTC-aware.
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
        # The default repr lists the wrapped type's arguments, such as
        # ``UTCDateTime(fsp=6)``, which ``__init__`` does not accept. Schema
        # tools such as Alembic autogenerate render a column type from its repr,
        # and qualify only the outer name. The wrapped type is qualified here
        # through ``sa``, the name an Alembic migration imports SQLAlchemy as.
        module = type(self.impl).__module__
        if module.startswith("sqlalchemy.dialects."):
            prefix = "sa.dialects." + module.split(".")[2] + "."
        else:
            prefix = "sa."
        return f"{type(self).__name__}({prefix}{self.impl!r})"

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
# is mapped to ``UTCDateTime`` there.
_UTC_DATETIME_DIALECTS = frozenset({"sqlite", "mysql", "mariadb", "mssql"})


def _with_utc_storage(
    column_type: typing.Any, *, dialect_name: str, resolved_type: type | None
) -> typing.Any:
    """Wrap a ``DateTime`` field's column type in ``UTCDateTime`` where needed.

    Returns ``column_type`` unchanged on PostgreSQL and for any other field.
    """
    if (
        dialect_name in _UTC_DATETIME_DIALECTS
        and resolved_type is _datetime
        and isinstance(column_type, sa_types.DateTime)
    ):
        return UTCDateTime(column_type)
    return column_type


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
    """JSON type for MSSQL using NVARCHAR storage with automatic serialization."""

    impl = mssql.NVARCHAR
    cache_ok = True

    def __init__(self, length: int | None = None) -> None:
        # Use NVARCHAR(MAX) by default for JSON storage
        super().__init__(length=length)

    @override
    def process_bind_param(self, value: typing.Any, dialect: typing.Any) -> typing.Any:
        """Serialize Python objects to JSON string when binding to database."""
        if value is None:
            return value
        return _custom_json_dumps(value)

    @override
    def process_result_value(
        self, value: typing.Any, dialect: typing.Any
    ) -> typing.Any:
        """Deserialize JSON string back to Python objects when reading from database."""
        if value is None:
            return value
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError):
            # If we can't parse as JSON, return the raw value
            return value


def _get_identity_type() -> type[sa_types.TypeEngine[typing.Any]]:
    """Retrieve the configured data type for AutoGenerated Identifiers

    If `current_domain` is not yet available, it simply means that Protean is still being loaded.
    Default to `Identity.STRING`
    """
    if current_domain.config["identity_type"] == IdentityType.INTEGER.value:
        return _IntegerIdentity
    elif current_domain.config["identity_type"] == IdentityType.STRING.value:
        return sa_types.String
    elif current_domain.config["identity_type"] == IdentityType.UUID.value:
        return GUID
    else:
        raise ConfigurationError(
            f"Unknown Identity Type {current_domain.config['identity_type']}"
        )


def _checked_identity_field(
    element_cls: typing.Any, provider: BaseDatabase
) -> typing.Any:
    """The identifier field ``_refuse_unstorable_identity`` checks, or ``None``.

    Returns ``None`` for an abstract element, an element of an event-sourced
    aggregate, an element with no identifier, an identifier the database
    assigns, and an element whose custom database model for ``provider``
    declares the identity column.
    """
    meta = element_cls.meta_
    cluster = getattr(meta, "aggregate_cluster", None) or element_cls
    if getattr(meta, "abstract", False) or getattr(
        cluster.meta_, "is_event_sourced", False
    ):
        return None

    id_fld = id_field(element_cls)
    if id_fld is None or getattr(id_fld, "increment", False):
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
        and isinstance(vars(custom_model).get(attribute_name), Column)
    ):
        return None

    return id_fld


def _declared_identity_settings(
    element_cls: typing.Any, id_fld: typing.Any
) -> tuple[typing.Any, typing.Any] | None:
    """The ``(identity_type, identity_strategy)`` the identifier field sets.

    Either value is ``None`` when the field leaves it to the domain. Returns
    ``None`` when the framework does not generate the identity: the field
    has a default or is neither an ``Identifier`` nor an ``Auto``.
    """
    spec = getattr(element_cls, "__protean_field_meta__", {}).get(id_fld.field_name)
    if spec is not None:
        if spec.field_kind not in ("identifier", "auto") or spec.default is not _UNSET:
            return None
        return (
            getattr(spec, "_identity_type", None),
            getattr(spec, "_identity_strategy", None),
        )
    if getattr(id_fld, "_auto_generated", False):
        return None, None
    return None


def _refuse_unstorable_identity(
    element_cls: typing.Any, provider: BaseDatabase
) -> None:
    """Refuse an identity this SQL provider cannot store.

    Applies to an identifier that ``_generate_identity`` fills in: an ``Auto``,
    an ``Identifier`` with no default, or the implicit ``id``. Its effective
    ``identity_type`` and ``identity_strategy`` are the field's own when set,
    and the domain configuration otherwise. Two cases are refused:

    - An integer identity under the ``uuid`` strategy, which makes a 128-bit
      number no SQL integer column holds.
    - An identity that is not an integer on a domain whose ``identity_type``
      is ``integer``, where the column is an integer column.

    Skipped: identifiers the database assigns (``increment=True``), abstract
    elements, the elements of an event-sourced aggregate, and an element whose
    custom database model for this provider declares the identity column.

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
    domain_type = config["identity_type"]
    identity_type = identity_type or domain_type
    identity_strategy = identity_strategy or config["identity_strategy"]
    integer = IdentityType.INTEGER.value
    element_type = getattr(element_cls, "element_type", None)
    kind = element_type.value.title() if element_type else "Element"
    owner = (
        f"{kind} `{element_cls.__name__}` "
        f"on provider `{provider.name}` ({provider.database_type})"
    )

    if identity_type == integer and identity_strategy == IdentityStrategy.UUID.value:
        if domain_type == integer:
            reason = "no SQL integer column holds it"
        else:
            reason = (
                "SQL providers do not support it. The column type follows the "
                f'domain `identity_type` ("{domain_type}"), not the field'
            )
        raise ConfigurationError(
            f"{owner} uses an integer identity under the `uuid` identity "
            f"strategy. The `uuid` strategy makes a 128-bit integer, and "
            f'{reason}. Set `identity_strategy = "function"` with an '
            f"`identity_function` that returns integers that fit the column, "
            f"so the id is set when the object is created. Or declare the "
            f"identifier as `Auto(increment=True)`, so the database assigns "
            f"the id on the first save."
        )

    if domain_type == integer and identity_type != integer:
        raise ConfigurationError(
            f"{owner} generates a {identity_type} identity, but the domain "
            f'`identity_type` is "integer", so its column is an integer column. '
            f"The column type follows the domain setting, not the field. Drop "
            f"`identity_type` from the field, or store the identifier in a "
            f"domain whose `identity_type` matches it."
        )


def _default(value: typing.Any) -> typing.Any:
    """A function that gets called for objects that can't otherwise be serialized.
    We handle the special case of Value Objects here.

    `TypeError` is raised for unknown types.
    """
    if isinstance(value, BaseValueObject):
        return value.to_dict()
    raise TypeError()


def _custom_json_dumps(value: typing.Any) -> str:
    """Custom JSON Serializer method to handle the special case of ValueObject deserialization.

    This method is passed into sqlalchemy as a value for param `json_serializer` in the call to `create_engine`.
    """
    return json.dumps(value, default=_default)


def _union_column_arm(python_type: typing.Any) -> typing.Any:
    """The arm of an Optional/Union annotation whose column a field gets.

    ``str | None`` gives ``str``. A union with more than one arm besides
    ``None``, led by a ``Literal``, gives ``None``; ``Literal["a"] | None``
    gives the ``Literal``. An annotation that is not a union comes back
    unchanged.
    """
    # Unwrap Optional/Union: str | None → str
    origin = typing.get_origin(python_type)
    if origin is types.UnionType or origin is typing.Union:
        args = [a for a in typing.get_args(python_type) if a is not type(None)]
        # A union led by a Literal (Literal[1] | str) can hold values of more
        # than one type, so it gets no column type. A union led by any other
        # arm keeps that arm's column, as it did before Literals resolved.
        if len(args) > 1 and typing.get_origin(args[0]) is typing.Literal:
            return None
        if args:
            python_type = args[0]
    return python_type


def _literal_value_type(literal: typing.Any) -> type | None:
    """The one mapped type every value of ``literal`` has, or ``None``."""
    # Literal["a", "b"] → str. Exact type() matching keeps bool apart from
    # int, so mixed choices such as [True, 1] stay unresolved.
    value_types = {type(v) for v in typing.get_args(literal)}
    if len(value_types) == 1:
        (value_type,) = value_types
        if value_type in _PYTHON_TYPE_TO_SA:
            return value_type
    return None


def _resolve_python_type(shim: ResolvedField) -> type | None:
    """Extract the core Python type from a ResolvedField.

    Unwraps Optional/Union, and normalises generic aliases
    (``list[X]`` → ``list``, ``dict[K,V]`` → ``dict``). A ``Literal`` (the
    type a field with ``choices`` resolves to) whose values all share one
    mapped type resolves to that type. Any other ``Literal``, or any other
    annotation that is not a class, gives ``None``.
    """
    python_type = _union_column_arm(shim._python_type)
    if python_type is None:
        return None
    origin = typing.get_origin(python_type)

    if origin is typing.Literal:
        return _literal_value_type(python_type)

    # Handle generic aliases: list[X] → list, dict[K, V] → dict
    if origin is list or python_type is list:
        return list
    if origin is dict or python_type is dict:
        return dict

    return python_type if isinstance(python_type, type) else None


# Python-type-to-SQLAlchemy-type mapping
_PYTHON_TYPE_TO_SA: dict[type, type] = {
    bool: sa_types.Boolean,
    int: sa_types.Integer,
    float: sa_types.Float,
    decimal.Decimal: sa_types.Numeric,
    str: sa_types.String,
    _datetime: sa_types.DateTime,
    _date: sa_types.Date,
    dict: sa_types.JSON,
    list: sa_types.JSON,
}


# Lookup operators supported inside a partial-index ``where=`` predicate.
# Kept deliberately small: a partial index predicate is a filter, not a full
# query, so only comparison/membership/null lookups make sense here.
_PARTIAL_INDEX_OPS = {
    "exact": lambda c, v: c == v,
    "in": lambda c, v: c.in_(v),
    "gt": lambda c, v: c > v,
    "gte": lambda c, v: c >= v,
    "lt": lambda c, v: c < v,
    "lte": lambda c, v: c <= v,
    "isnull": lambda c, v: c.is_(None) if v else c.isnot(None),
}

# The SQLAlchemy dialect implementation to compile ``CreateIndex`` against, for
# each dialect the framework renders index DDL for. The rendered set is owned by
# ``RENDERED_INDEX_DIALECTS`` in ``protean.core.index`` (the same set
# ``validate_indexes`` accepts a ``RawIndex`` dialect against), and
# ``render_index_ddl`` rejects any name outside it, so the accepted set and the
# rendered set cannot drift. Adding a dialect to the core constant requires
# adding its factory here; ``test_factory_map_covers_every_rendered_dialect``
# fails if the two go out of step.
#
# SQLAlchemy's ``psql.dialect`` / ``mssql.dialect`` factories are declared
# without full annotations, so mypy flags the calls as untyped even though the
# package ships ``py.typed``. The sqlite and mysql equivalents are annotated.
# Typing the map values as a zero-arg callable keeps the call site clean and
# needs no per-call ignore. MariaDB has no module-level factory, so the dialect
# class stands in for one.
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

# Dialects that support each opt-in index feature.
_PARTIAL_INDEX_DIALECTS = frozenset({"postgresql", "sqlite"})
_INCLUDE_INDEX_DIALECTS = frozenset({"postgresql", "mssql"})

# SQLAlchemy reports two dialect names for the one provider: ``mysql+pymysql://``
# is ``mysql`` and ``mariadb+pymysql://`` is ``mariadb``. Every branch that keys
# off the dialect name has to accept both, so they are named once here.
_MYSQL_DIALECTS = frozenset({"mysql", "mariadb"})

# The charset is pinned, not configurable: Protean stores 4-byte characters, and
# any narrower charset silently truncates or raises on them. The collation is
# configurable through the ``collation`` config key, and must be one of this
# charset's — MySQL rejects a mismatched pair at CREATE TABLE. Both are emitted
# as table defaults, which every column inherits.
#
# MySQL 8 defaults to ``utf8mb4_0900_ai_ci`` and MariaDB to
# ``utf8mb4_uca1400_ai_ci``. Both are accent-insensitive and case-insensitive, so
# ``exact``, ``contains``, ``startswith`` and ``endswith`` would all match
# case-insensitively on a table that takes the server default. The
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
# 4 bytes, so a VARCHAR longer than 768 characters cannot be indexed in full —
# which is what a primary key, a unique constraint, or any declared index needs.
_MYSQL_MAX_INDEX_KEY_BYTES = 3072
_MYSQL_BYTES_PER_CHAR = 4
_MYSQL_MAX_INDEXED_VARCHAR = _MYSQL_MAX_INDEX_KEY_BYTES // _MYSQL_BYTES_PER_CHAR

# Width of a string identity column, and so of any column referencing one.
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
    ``validate_indexes`` accepts a ``RawIndex`` dialect against, so a dialect a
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
    """The lookup `provider` registers under `lookup_name`, comparing `column`
    of `model` with `value`."""
    # Every lookup registered on ``SADatabase`` is a ``DefaultLookup``, which
    # declares ``as_expression``; ``get_lookup`` returns the wider type.
    lookup_class = typing.cast("type[DefaultLookup]", provider.get_lookup(lookup_name))
    return lookup_class(column, value, database_model_cls=model)


def _q_field_names(criteria: Q) -> set[str]:
    """Collect the field names referenced by a ``Q`` predicate (recursively)."""
    names: set[str] = set()
    for child in criteria.children:
        if isinstance(child, Q):
            names |= _q_field_names(child)
        else:
            names.add(child[0].split("__")[0])
    return names


def _partial_index_predicate(
    criteria: Q, column_for: Callable[[str], typing.Any]
) -> typing.Any:
    """Render a :class:`~protean.utils.query.Q` into a SQLAlchemy expression.

    Used to compile an :class:`~protean.core.index.Index` ``where=`` predicate
    into the dialect-specific partial-index clause (``postgresql_where`` /
    ``sqlite_where``).
    """
    clauses = []
    for child in criteria.children:
        if isinstance(child, Q):
            clauses.append(_partial_index_predicate(child, column_for))
            continue

        key, value = child
        parts = key.split("__")
        field_name = parts[0]
        op = parts[1] if len(parts) > 1 else "exact"
        if op not in _PARTIAL_INDEX_OPS:
            raise IncorrectUsageError(
                f"Lookup '{op}' is not supported in a partial-index `where=` "
                f"predicate. Supported: {sorted(_PARTIAL_INDEX_OPS)}."
            )
        clauses.append(_PARTIAL_INDEX_OPS[op](column_for(field_name), value))

    combined = and_(*clauses) if criteria.connector == criteria.AND else or_(*clauses)
    return ~combined if criteria.negated else combined


def _index_dialect_kwargs(
    index: ProteanIndex,
    name: str,
    column_for: Callable[[str], typing.Any],
    attr_for: dict[str, str],
    dialect_name: str,
    owner_name: str,
) -> dict[str, typing.Any]:
    """SQLAlchemy ``Index`` kwargs for ``index`` on ``dialect_name``.

    Logs a warning and drops ``where=`` or ``include=`` when the dialect cannot
    express it.
    """
    kwargs: dict[str, typing.Any] = {"unique": index.unique}

    if index.where is not None:
        if dialect_name in _PARTIAL_INDEX_DIALECTS:
            kwargs[f"{dialect_name}_where"] = _partial_index_predicate(
                index.where, column_for
            )
        else:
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
                attr_for.get(f, f) for f in index.include
            ]
        else:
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
    """The raw indexes ``table`` declares for its provider's dialect."""
    return _raw_indexes_by_table.get(table, [])


def _make_sa_indexes(
    declared: typing.Any,
    column_for: Callable[[str], typing.Any],
    attr_for: dict[str, str],
    table_name: str,
    dialect_name: str,
    owner_name: str,
) -> tuple[list[SAIndex], list[RawIndex]]:
    """Core translation of portable ``Index`` declarations into SQLAlchemy.

    Column-agnostic so it can serve both the live model path (columns resolved
    from the mapped class) and the DDL-rendering path (columns from a throwaway
    table). Returns ``(sa_indexes, raw_indexes)``.
    """
    sa_indexes: list[SAIndex] = []
    raw_indexes: list[RawIndex] = []

    for index in declared:
        if isinstance(index, RawIndex):
            raw_indexes.append(index)
            continue
        if not isinstance(index, ProteanIndex):
            continue

        name = index.resolved_name(table_name)
        columns = [
            column_for(f).desc() if f in index.desc else column_for(f)
            for f in index.fields
        ]
        kwargs = _index_dialect_kwargs(
            index, name, column_for, attr_for, dialect_name, owner_name
        )
        sa_indexes.append(SAIndex(name, *columns, **kwargs))

    return sa_indexes, raw_indexes


def _attribute_map(entity_cls: typing.Any) -> dict[str, str]:
    """Map declared field names to their persisted column attribute names."""
    return {
        name: field_obj.attribute_name or name
        for name, field_obj in fields(entity_cls).items()
    }


def _merge_table_args(
    existing: typing.Any,
    sa_indexes: list[SAIndex],
    table_kwargs: dict[str, typing.Any] | None = None,
) -> tuple[typing.Any, ...]:
    """Append SQLAlchemy ``Index`` objects and table kwargs to ``__table_args__``.

    SQLAlchemy allows ``__table_args__`` to be a dict (table kwargs), a tuple of
    positional args, or a tuple whose last element is a dict of table kwargs.
    The trailing dict (when present) must stay last, so indexes are inserted
    before it and ``table_kwargs`` is merged into it. Everything the model
    declares is preserved, except the keys in ``table_kwargs``: those are the
    provider's charset and collation, and they win.

    They have to. The pair has to agree, so a model setting only
    ``mysql_charset`` gets the provider's collation over a different character
    set and MySQL rejects the table with error 1253. Setting both would be
    worse: it silently drops the case-sensitive collation every string lookup
    in the framework depends on.
    """
    indexes = tuple(sa_indexes)
    extra = dict(table_kwargs or {})

    if not existing:
        return (*indexes, extra) if extra else indexes
    if isinstance(existing, dict):
        # Pure table-kwargs dict — indexes go first, dict stays last.
        return (*indexes, {**existing, **extra})
    existing = tuple(existing)
    if existing and isinstance(existing[-1], dict):
        return (*existing[:-1], *indexes, {**existing[-1], **extra})
    return (*existing, *indexes, extra) if extra else (*existing, *indexes)


def _mysql_table_kwargs(
    dialect_name: str, options: dict[str, typing.Any]
) -> dict[str, typing.Any]:
    """Table-level kwargs for MySQL or MariaDB.

    SQLAlchemy keys dialect table kwargs by dialect name, and quietly ignores a
    prefix that does not match — ``mysql_charset`` on the ``mariadb`` dialect
    emits no ``CHARSET`` clause and raises nothing — so the prefix comes from
    the live dialect name rather than a fixed string.

    The engine and row format are named rather than inherited from the server,
    because two of the provider's guarantees rest on them. ``ADR-0027`` makes
    the Unit of Work one real transaction, which a MyISAM table cannot give at
    all, and ``default_storage_engine`` is an operator setting. The 3072-byte
    index key the width guard checks against is the ``DYNAMIC`` and
    ``COMPRESSED`` limit; under ``COMPACT`` or ``REDUNDANT`` it is 767, so the
    guard would pass a key the server then refuses.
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


def _owns_schema_through_a_custom_model(entity_cls: typing.Any) -> bool:
    """Whether a custom database model declares this entity's MySQL columns.

    The offline renderer has no engine and builds a throwaway table, so it
    cannot see the columns such a model declares. Measuring the entity's fields
    instead answers the wrong question in both directions: it rejects an index
    over a column the model narrowed, and passes one over a column the model
    widened past the cap. So the renderer leaves those alone and ``protean db
    setup`` catches them against the real columns.

    MariaDB has no database type of its own; a model for either server is
    registered under ``mysql``.
    """
    if _domain_context_stack.top is None:
        return False
    registered = current_domain._database_models.get(
        _fully_qualified_name(entity_cls), {}
    )
    return bool(registered.get(MysqlDatabase.database_type) or registered.get(None))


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
# storage with it. The manual says the switch is at 24; both servers actually
# make FLOAT(24) four bytes and FLOAT(25) eight, so the measurement wins.
_MYSQL_FLOAT_MAX_SINGLE_PRECISION = 24

# Bytes a DECIMAL's digits pack into: four per nine digits, then this much for
# what is left over, applied to the integer and fractional parts separately.
_MYSQL_DECIMAL_LEFTOVER_BYTES = (0, 1, 1, 2, 2, 3, 3, 4, 4)

# A DATETIME is five bytes plus its fractional-second digits, one byte per two.
_MYSQL_DATETIME_BASE_BYTES = 5


def _mysql_decimal_key_width(precision: int | None, scale: int | None) -> int:
    """Bytes a DECIMAL column contributes to an index key.

    MySQL's own packing: nine digits per four bytes, with a partial group
    costing ``_MYSQL_DECIMAL_LEFTOVER_BYTES``. Integer and fractional digits
    pack separately. With no precision declared the column is the server
    default, ``DECIMAL(10,0)``.
    """
    precision = 10 if precision is None else precision
    scale = 0 if scale is None else scale
    integer_digits = max(precision - scale, 0)

    def packed(digits: int) -> int:
        return (digits // 9) * 4 + _MYSQL_DECIMAL_LEFTOVER_BYTES[digits % 9]

    return packed(integer_digits) + packed(scale)


def _mysql_datetime_key_width(fsp: int | None) -> int:
    """Bytes a DATETIME contributes, from its fractional-second precision."""
    return _MYSQL_DATETIME_BASE_BYTES + ((fsp or 0) + 1) // 2


def _mysql_fixed_column_key_width(column_type: typing.Any) -> int:
    """Bytes a non-string mapped column contributes to an index key.

    Walks the MRO so a dialect subclass is measured as what it is: MySQL's
    ``DATETIME`` carries the fractional-second digits the provider pins, and
    ``BigInteger`` has to be found before ``Integer``. A type not listed
    contributes nothing, which keeps an exotic column from being rejected on a
    guess; one that overruns still gets MySQL's own error.
    """
    if isinstance(column_type, UTCDateTime):
        column_type = column_type.impl
    if isinstance(column_type, sa_types.DateTime):
        return _mysql_datetime_key_width(getattr(column_type, "fsp", None))

    # ``Double``, ``DOUBLE`` and ``REAL`` all subclass ``Float``, so the MRO
    # would find the four-byte entry for columns MySQL stores in eight. REAL is
    # a DOUBLE unless the server runs with ``REAL_AS_FLOAT``, which is off by
    # default; counting it as eight over-counts only there, and only for a key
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
    """The same, for a declared field, which is all the renderer can see.

    A ``DateTime`` field is mapped to ``DATETIME(6)`` by ``_mysql_column_type``,
    so it is measured at that precision here.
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
    if python_type is _datetime:
        return _mysql_datetime_key_width(_MYSQL_DATETIME_FSP)
    if python_type is decimal.Decimal:
        return _mysql_decimal_key_width(
            getattr(field_obj, "precision", None), getattr(field_obj, "scale", None)
        )
    return 0


def _mysql_identity_key_width() -> int:
    """Bytes an identity column contributes to an index key.

    Mapped by ``_get_identity_type`` from the domain's ``identity_type``, not
    from anything the field declares: a string identity is VARCHAR(255), a UUID
    is CHAR(32), an integer is INT. The integer is only four bytes, and four
    bytes is the whole difference at the boundary: a ``VARCHAR(768)`` fills the
    budget, so an index over it and the identity is 3076 and refused.
    """
    identity_type = _get_identity_type()
    if identity_type is sa_types.String:
        return _IDENTITY_STRING_LENGTH * _MYSQL_BYTES_PER_CHAR
    if identity_type is GUID:
        return 32 * _MYSQL_BYTES_PER_CHAR
    return _MYSQL_FIXED_KEY_WIDTHS[sa_types.Integer]


def _mysql_field_key_width(
    field_name: str,
    field_obj: typing.Any,
    unbounded: list[str],
    json_columns: list[str],
) -> int:
    """The InnoDB key width in bytes of one field an index names.

    Appends ``field_name`` to ``unbounded`` when the field is stored as
    ``TEXT`` or BLOB, and to ``json_columns`` when it is stored as ``JSON``.
    Such a field, and a field that is not a mapped column, gives 0.
    """
    # An identifier, and an association column referencing one, are both
    # sized from the domain's ``identity_type`` rather than from anything
    # the field declares. A ``_ReferenceField`` is not a ``ResolvedField``,
    # so it has to be handled ahead of that check.
    if type(field_obj) is _ReferenceField or (
        isinstance(field_obj, ResolvedField) and field_obj.identifier
    ):
        return _mysql_identity_key_width()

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

    ``index`` may name a declared field or the persisted attribute behind it.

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
    entity_fields = {**attributes(entity_cls), **fields(entity_cls)}
    for field_name in index.fields:
        field_obj = entity_fields.get(field_name)
        # A value-object attribute arrives as a ``_ShadowField`` wrapping the
        # value object's own field. Unwrap it the way the model mapper does.
        if isinstance(field_obj, _ShadowField):
            field_obj = field_obj.field_obj

        width += _mysql_field_key_width(field_name, field_obj, unbounded, json_columns)
    return width, unbounded, json_columns


def _mysql_index_key_width_from_columns(
    index: typing.Any, column_for: Callable[[str], typing.Any]
) -> tuple[int, list[str], list[str]]:
    """Bytes the columns of ``index`` contribute, and any MySQL cannot index.

    The column-mapping loop leaves an attribute alone when the model already
    declares it, so a custom database model decides its own column widths. It
    can narrow a wide field or widen a narrow one, and InnoDB measures the
    column. Measuring the field instead rejected an index over a narrowed
    column and passed one over a widened column, which then failed at
    ``create_all()`` with the 1071 this guard exists to replace.

    A column ``column_for`` cannot resolve is skipped: indexing a value object
    by its logical name is one such case, and ``_make_sa_indexes`` raises its
    own error for it.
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
        # an instance of it.
        if isinstance(
            column_type,
            (sa_types.Text, sa_types.LargeBinary, sa_types.PickleType),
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

    The column-level guard in the model builder only sees a field's own
    ``identifier`` / ``unique`` flags, so an index declared through the public
    ``Index(...)`` API reached ``create_all()`` and failed there with MySQL's
    ``Specified key was too long`` instead of a message naming the fields.
    Composite indexes are summed, since InnoDB caps the whole key.

    Pass ``column_for`` to measure the columns the model will really index,
    which is what InnoDB caps. The offline renderer builds a throwaway table
    whose columns carry no real types, so it measures the declared fields.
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
        raise IncorrectUsageError(
            f"Index {name!r} on '{entity_cls.__name__}' covers "
            f"{', '.join(unbounded)}, which "
            f"{'map' if len(unbounded) > 1 else 'maps'} to a TEXT or BLOB "
            f"column. InnoDB cannot index either without a prefix length. "
            f"Give the field a max_length (e.g. Field(max_length=255)), or "
            f"map it to a VARCHAR column."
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


def _build_sa_indexes(
    model_cls: typing.Any, entity_cls: typing.Any, dialect_name: str
) -> tuple[list[SAIndex], list[RawIndex]]:
    """Translate an entity's ``Index`` declarations into SQLAlchemy constructs.

    Returns a tuple of ``(sa_indexes, raw_indexes)``: SQLAlchemy ``Index``
    objects to attach to the table, and any :class:`RawIndex` escape-hatch
    declarations whose verbatim DDL must be emitted separately.
    """
    declared = getattr(entity_cls.meta_, "indexes", ()) or ()
    if not declared:
        return [], []

    attr_for = _attribute_map(entity_cls)

    def column_for(field_name: str) -> typing.Any:
        return getattr(model_cls, attr_for.get(field_name, field_name))

    def declared_column_for(field_name: str) -> typing.Any:
        """``column_for`` without the AttributeError, for the width guard."""
        return getattr(model_cls, attr_for.get(field_name, field_name), None)

    if dialect_name in _MYSQL_DIALECTS:
        _check_mysql_index_key_widths(declared, entity_cls, declared_column_for)

    return _make_sa_indexes(
        declared,
        column_for,
        attr_for,
        model_cls.derive_schema_name(),
        dialect_name,
        entity_cls.__name__,
    )


def render_index_ddl(entity_cls: typing.Any, dialect_name: str) -> list[str]:
    """Render an entity's index declarations to ``CREATE INDEX`` DDL strings.

    Needs no database connection. On the MySQL and MariaDB dialects it needs an
    active domain context, because an identifier column is sized from the
    domain's ``identity_type``. ``write_index_ddl`` pushes one.

    Returns:
        One statement per declared index for ``dialect_name``, including the
        raw indexes written for that dialect. An empty list when the entity
        declares no indexes.

    Raises:
        IncorrectUsageError: ``dialect_name`` is not a member of
            :data:`~protean.core.index.RENDERED_INDEX_DIALECTS`, or, on MySQL
            and MariaDB, an index key is wider than InnoDB allows.
    """
    # Falling back to another dialect's compiler would emit that dialect's DDL
    # under the requested name, so an unknown dialect is refused.
    check_index_ddl_dialect(dialect_name)

    declared = getattr(entity_cls.meta_, "indexes", ()) or ()
    if not declared:
        return []

    if dialect_name in _MYSQL_DIALECTS and not _owns_schema_through_a_custom_model(
        entity_cls
    ):
        # Same guard as the live model builder. Rendering is offline, but the
        # DDL it writes is meant to be applied, and InnoDB rejects an oversized
        # key at apply time with an error that names no fields.
        _check_mysql_index_key_widths(declared, entity_cls)

    attr_for = _attribute_map(entity_cls)
    table_name = entity_cls.meta_.schema_name or entity_cls.derive_schema_name()

    # Throwaway table with a column for every field any index references.
    referenced: set[str] = set()
    for index in declared:
        if isinstance(index, ProteanIndex):
            referenced.update(index.fields)
            referenced.update(index.include)
            if index.where is not None:
                referenced.update(_q_field_names(index.where))

    metadata = MetaData()
    columns = {
        field: Column(attr_for.get(field, field), sa_types.String())
        for field in referenced
    }
    table = Table(table_name, metadata, *columns.values())

    def column_for(field_name: str) -> typing.Any:
        return table.c[attr_for.get(field_name, field_name)]

    sa_indexes, raw_indexes = _make_sa_indexes(
        declared, column_for, attr_for, table_name, dialect_name, entity_cls.__name__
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


def _mysql_column_type(
    sa_type_cls: typing.Any,
    type_kwargs: dict[str, typing.Any],
    *,
    resolved_type: type | None,
    attribute_name: str,
    owner_name: str,
    is_key_column: bool,
) -> tuple[typing.Any, dict[str, typing.Any]]:
    """Adjust a mapped column type for MySQL and MariaDB.

    What differs from the other dialects:

    * ``DATETIME`` drops microseconds unless the column declares fractional
      seconds.
    * MySQL cannot create a ``VARCHAR`` without a length, so a ``String`` field
      with no ``max_length`` becomes ``TEXT``. A ``TEXT`` column cannot be a
      primary key or carry a unique constraint without an index prefix length,
      so that combination raises instead, as does a ``VARCHAR`` past InnoDB's
      3072-byte key limit.
    * A ``JSON`` column is indexable only through a generated column on a JSON
      path, so a ``Dict`` or ``List`` used as a key column raises.
    * A ``PickleType`` column is a BLOB, which has the same prefix-length
      problem as ``TEXT``, so a key column stored as one raises too.

    Returns the (possibly replaced) type class and its keyword arguments.
    """
    kwargs = dict(type_kwargs)

    if resolved_type is _datetime and sa_type_cls is sa_types.DateTime:
        kwargs["fsp"] = _MYSQL_DATETIME_FSP
        return mysql.DATETIME, kwargs

    if sa_type_cls is mysql.JSON and is_key_column:
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
            f"unique column holding JSON. MySQL indexes a JSON column only "
            f"through a generated column on a JSON path, which Protean does "
            f"not emit, so the constraint cannot be created."
        )

    # ``ValueObjectList(..., pickled=True)`` reaches here as ``PickleType``,
    # which is a BLOB. InnoDB cannot index one without a prefix length, so a
    # unique constraint on it fails at ``CREATE TABLE`` with 1170. The declared
    # ``Index`` path already refuses these; this is the column-flag path.
    if (
        is_key_column
        and isinstance(sa_type_cls, type)
        and issubclass(sa_type_cls, (sa_types.LargeBinary, sa_types.PickleType))
    ):
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
            f"unique column stored as a BLOB. InnoDB cannot index a BLOB "
            f"without a prefix length, so it cannot carry a key. Drop the "
            f"constraint, or store the value in a bounded String column."
        )

    if sa_type_cls is not sa_types.String:
        return sa_type_cls, kwargs

    length = kwargs.get("length")

    if not length:
        if is_key_column:
            raise IncorrectUsageError(
                f"Field '{attribute_name}' on '{owner_name}' is a primary key or "
                f"unique column with no max_length. MySQL cannot index a TEXT "
                f"column without a prefix length, so declare one "
                f"(e.g. Field(max_length=255))."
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


def _field_mapping_for(field_obj: typing.Any) -> typing.Any:
    """Return SQLAlchemy-equivalent type for Protean's field"""
    # Handle ResolvedField: resolve Python type → SA type
    if isinstance(field_obj, ResolvedField):
        if field_obj.increment:
            return sa_types.Integer
        if field_obj.identifier:
            return _get_identity_type()
        python_type = _resolve_python_type(field_obj)
        # VO subclass → PickleType
        if isinstance(python_type, type) and issubclass(python_type, BaseValueObject):
            return sa_types.PickleType
        if python_type is None:
            return sa_types.String
        return _PYTHON_TYPE_TO_SA.get(python_type, sa_types.String)

    # Association/embedded field descriptors
    field_cls = type(field_obj)
    if field_cls is _ReferenceField:
        return _get_identity_type()
    if field_cls is ValueObject:
        return sa_types.PickleType
    if field_cls is ValueObjectList:
        return sa_types.PickleType
    return sa_types.String


def _column_resolved_type(field_obj: typing.Any) -> type[typing.Any] | None:
    """The Python type the dialect checks read off a field.

    A ``ValueObjectList`` counts as ``list``. A field that is neither a
    ``ResolvedField`` nor a ``ValueObjectList`` has none.
    """
    if isinstance(field_obj, ResolvedField):
        return _resolve_python_type(field_obj)
    elif isinstance(field_obj, ValueObjectList):
        return list
    else:
        return None


def _postgresql_array_item_type(content_type: typing.Any, pickled: bool) -> typing.Any:
    """The SQLAlchemy type of one element in a PostgreSQL ``ARRAY`` column."""
    # Treat `ValueObject` differently because it is a field object instance,
    #   not a field type class
    #
    # `ValueObject` instances are essentially treated as `Dict`. If not pickled,
    #   they are persisted as JSON.
    _is_vo = isinstance(content_type, ValueObject) or (
        isinstance(content_type, type) and issubclass(content_type, BaseValueObject)
    )
    if _is_vo:
        if not pickled:
            return psql.JSON
        else:
            return sa_types.PickleType
    elif isinstance(content_type, FieldSpec):
        # FieldSpec from Dict() / String() etc.
        # Resolve the underlying python_type
        # to pick the right SA column type.
        ct_type = content_type.python_type
        # Unwrap Union types (e.g. dict | list
        # from Dict()) to the first branch.
        origin = typing.get_origin(ct_type)
        if origin is types.UnionType or origin is typing.Union:
            ct_type = typing.get_args(ct_type)[0]
        return _PYTHON_TYPE_TO_SA.get(ct_type, sa_types.String)
    elif content_type is not None and isinstance(content_type, type):
        return _PYTHON_TYPE_TO_SA.get(content_type, sa_types.String)
    else:
        return sa_types.String


def _postgresql_column_type(
    sa_type_cls: typing.Any,
    field_obj: typing.Any,
    resolved_type: type[typing.Any] | None,
    pickled: bool,
) -> tuple[typing.Any, list[typing.Any]]:
    """Map a dict field to ``JSON`` and a list field to ``ARRAY`` on PostgreSQL.

    Returns the type class and its positional arguments.
    """
    type_args: list[typing.Any] = []
    if resolved_type is dict and not pickled:
        sa_type_cls = psql.JSON

    if resolved_type is list and not pickled:
        sa_type_cls = psql.ARRAY

        # Associate Content Type
        content_type = getattr(field_obj, "content_type", None)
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
    # SQL Server doesn't have native JSON/Array types, use custom JSON type for JSON-like data
    if resolved_type is dict and not pickled:
        sa_type_cls = MSSQLJSON
        type_args.append(None)  # NVARCHAR(MAX) with JSON serialization

    if resolved_type is list and not pickled:
        sa_type_cls = MSSQLJSON
        type_args.append(None)  # Store as JSON string with serialization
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
    # MySQL 8 has a real JSON type. It has no array type, so
    # a list goes to JSON as well — the same call MSSQL makes
    # through ``MSSQLJSON``. MariaDB's ``JSON`` is an alias
    # for ``LONGTEXT`` with a CHECK constraint, and both
    # round-trip a Python list or dict through the engine's
    # JSON serializer.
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
    """The length, or the precision and scale, of a field's column type."""
    type_kwargs: dict[str, typing.Any] = {}

    # For identifier fields mapped to String, set the identity
    # length.
    #   Without explicit length, we are leaving the decision to the database. And that
    #   will not work for MSSQL.
    if field_obj.identifier and sa_type_cls == sa_types.String:
        type_kwargs["length"] = _IDENTITY_STRING_LENGTH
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
        type_kwargs["length"] = _IDENTITY_STRING_LENGTH
    elif (
        resolved_type is str
        and isinstance(field_obj, ResolvedField)
        and not field_obj.identifier
    ):
        # ``_field_mapping_for`` types an identity column, not
        # the field's own max_length, and an Integer or GUID
        # column takes no length.
        type_kwargs["length"] = field_obj.max_length
    elif resolved_type is decimal.Decimal and isinstance(field_obj, ResolvedField):
        # NUMERIC(precision, scale); without them the column is
        # arbitrary-precision (lossless) on backends that support it.
        if field_obj.precision is not None:
            type_kwargs["precision"] = field_obj.precision
        if field_obj.scale is not None:
            type_kwargs["scale"] = field_obj.scale
    return type_kwargs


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
    """Refuse a SQL Server key column mapped to a ``VARCHAR`` with no length.

    Raises:
        IncorrectUsageError: The column is a primary key or unique, and has
            no ``max_length``.
    """
    # MSSQL requires explicit length on VARCHAR columns used
    # as primary keys or in unique constraints.  Raise early
    # with a clear message instead of letting the DB fail with
    # a cryptic "invalid for use as a key column" error.
    if (
        dialect_name == "mssql"
        and sa_type_cls == sa_types.String
        and is_key_column
        and not type_kwargs.get("length")
    ):
        raise IncorrectUsageError(
            f"Field '{attribute_name}' on "
            f"'{owner_name}' is mapped to a "
            f"VARCHAR column and marked as "
            f"{'primary key' if col_args.get('primary_key') else 'unique'}. "
            f"MSSQL requires an explicit max_length for "
            f"indexed/unique string columns "
            f"(e.g. Field(max_length=255))."
        )


def _build_column(
    field_obj: typing.Any,
    attribute_name: str,
    entity_cls: typing.Any,
    dialect_name: str,
) -> Column[typing.Any]:
    """The ``Column`` that stores ``field_obj`` on ``dialect_name``.

    ``field_obj`` is the field itself, already unwrapped from any
    ``_ShadowField``, and ``attribute_name`` is the persisted attribute name.

    Raises:
        IncorrectUsageError: The dialect cannot store the field as a key
            column.
    """
    # Resolve the Python type for Pydantic shims (used in dialect checks)
    resolved_type = _column_resolved_type(field_obj)

    # Get the SA type, then upgrade to Database-specific Data Types
    sa_type_cls, type_args = _dialect_column_type(
        _field_mapping_for(field_obj), field_obj, resolved_type, dialect_name
    )

    # Default to the text type if no mapping is found
    if not sa_type_cls:
        sa_type_cls = sa_types.String

    # Build the column arguments
    col_args: dict[str, typing.Any] = {
        "primary_key": field_obj.identifier,
        "nullable": not field_obj.required,
        "unique": field_obj.unique,
    }

    type_kwargs = _column_type_kwargs(
        field_obj, sa_type_cls, resolved_type, dialect_name
    )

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

    column_type = _with_utc_storage(
        sa_type_cls(*type_args, **type_kwargs),
        dialect_name=dialect_name,
        resolved_type=resolved_type,
    )
    return Column(column_type, **col_args)


def _map_entity_columns(model_cls: typing.Any) -> None:
    """Set a ``Column`` on ``model_cls`` for every field of its entity.

    A field whose attribute ``model_cls`` already declares keeps that
    declaration.
    """
    entity_cls = model_cls.__dict__["meta_"].part_of
    for field_obj in attributes(entity_cls).values():
        # ``attribute_name`` is ``None`` only on an unbound Field; the
        # fields returned by ``attributes()`` are always bound.
        attribute_name = field_obj.attribute_name or field_obj.field_name
        assert attribute_name is not None

        # Map the field if not in attributes
        if attribute_name not in model_cls.__dict__:
            # Derive field based on field enclosed within ShadowField
            if isinstance(field_obj, _ShadowField):
                field_obj = field_obj.field_obj

            dialect_name = model_cls.__dict__["engine"].dialect.name
            column = _build_column(field_obj, attribute_name, entity_cls, dialect_name)
            setattr(model_cls, attribute_name, column)  # Set class attribute


class SqlalchemyModel(orm.DeclarativeBase, BaseDatabaseModel):
    """Model representation for the Sqlalchemy Database

    It satisfies `DatabaseModelPort` structurally. Subclassing the Port raises
    the metaclass conflict `TypeError`, because SQLAlchemy's declarative
    metaclass and the Protocol metaclass are unrelated.
    """

    @override
    def __init_subclass__(cls, **kwargs: typing.Any) -> None:
        # Update the class attrs with the entity attributes
        if "meta_" in cls.__dict__:
            _map_entity_columns(cls)

        # Translate portable Index declarations into table-level indexes.
        # Must happen before super().__init_subclass__() so the declarative
        # mapper picks up __table_args__ when it builds the Table.
        raw_indexes: list[RawIndex] = []
        raw_dialect = None
        if "meta_" in cls.__dict__:
            entity_cls = cls.__dict__["meta_"].part_of
            raw_dialect = cls.__dict__["engine"].dialect.name
            sa_indexes, raw_indexes = _build_sa_indexes(cls, entity_cls, raw_dialect)
            table_kwargs = _mysql_table_kwargs(
                raw_dialect, cls.__dict__.get("_type_options") or {}
            )
            if sa_indexes or table_kwargs:
                cls.__table_args__ = _merge_table_args(
                    cls.__dict__.get("__table_args__"), sa_indexes, table_kwargs
                )

        # Native optimistic-concurrency guard: with a ``_version`` column the
        # flush emits ``UPDATE … WHERE _version = :loaded`` and raises
        # ``StaleDataError`` when a concurrent commit already advanced the
        # version. Protean owns the version value (version_id_generator=False)
        # via ``protean.infra.dao_write._validate_and_update_version``, so the
        # guard rides the UnitOfWork's real transaction and raises on a
        # concurrent bump (ADR-0013, ADR-0027).
        version_col = cls.__dict__.get("_version")
        if version_col is not None:
            cls.__mapper_args__ = {
                **cls.__dict__.get("__mapper_args__", {}),
                "version_id_col": version_col,
                "version_id_generator": False,
            }

        super().__init_subclass__(**kwargs)

        # Emit verbatim DDL for RawIndex escape-hatch declarations whose
        # dialect matches the configured engine, on table creation.
        matching = [raw for raw in raw_indexes if raw.dialect == raw_dialect]
        for raw in matching:
            # ``DDL`` is declared without full annotations in SQLAlchemy,
            # so mypy reports the call as untyped. Scoped-ignore per the
            # external-lib precedent in the redis adapter.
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
    def from_entity(cls, entity: typing.Any) -> "SqlalchemyModel":
        """Convert the entity to a model object"""
        item_dict = cls._entity_to_dict(entity)

        # Serialize List-of-VOs to dicts for JSON/ARRAY(JSON) storage.
        # Works for both legacy ValueObjectList and ResolvedField.
        for attr_obj in attributes(cls.meta_.part_of).values():
            if isinstance(attr_obj, Reference):
                continue
            key = attr_obj.referenced_as or attr_obj.attribute_name
            assert key is not None
            value = item_dict.get(key)
            if (isinstance(attr_obj, ValueObjectList) and value) or (
                hasattr(attr_obj, "as_dict") and isinstance(value, (list, tuple))
            ):
                item_dict[key] = attr_obj.as_dict(value)
            elif _is_value_object_dict(attr_obj, value):
                # Serialize a dict-of-value-objects to plain dicts for storage.
                item_dict[key] = attr_obj.as_dict(value)

        return cls(**item_dict)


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
    """DAO implementation for Databases compliant with SQLAlchemy"""

    # An ``SADAO`` is always constructed with an ``SADatabase`` (see
    # ``SADatabase.dao_for``) and a ``SqlalchemyModel`` subclass; narrow the base
    # annotations so the SQLAlchemy-specific engine/session/table attributes
    # resolve.
    provider: "SADatabase"
    database_model_cls: type[SqlalchemyModel]

    def __init__(
        self,
        provider: "SADatabase",
        entity_cls: type["BaseEntity"],
        database_model_cls: type[SqlalchemyModel],
    ) -> None:
        self.provider = provider
        self.entity_cls = entity_cls
        self.database_model_cls = database_model_cls
        self.schema_name = entity_cls.meta_.schema_name

    @override
    def __repr__(self) -> str:
        return f"SQLAlchemyDAO <{self.entity_cls.__name__}>"

    def _build_filters(self, criteria: Q, model: typing.Any = None) -> typing.Any:
        """Recursively Build the filters from the criteria object.

        ``model`` is the mapped class (or an ``orm.aliased`` copy of it) whose
        columns the filters read. It defaults to the DAO's own model; the
        hold-back claim passes an alias to filter a second copy of the table.
        """
        model = self.database_model_cls if model is None else model
        # Decide the function based on the connector type
        func = and_ if criteria.connector == criteria.AND else or_
        params = []
        for child in criteria.children:
            if isinstance(child, Q):
                # Call the function again with the child. A negated node
                # negates a nested node as a whole.
                nested = self._build_filters(child, model)
                params.append(~nested if criteria.negated else nested)
            else:
                # Find the lookup class and the key
                stripped_key, lookup_name = split_lookup_key(child[0])
                lookup = _sql_lookup(
                    self.provider, lookup_name, stripped_key, child[1], model
                )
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
        """Filter objects from the sqlalchemy database"""
        conn = typing.cast(Session, session)
        qs = conn.query(self.database_model_cls)

        # Restrict the columns loaded to the selected fields (plus the primary
        # key, which SQLAlchemy always loads). Large/unneeded columns — JSON
        # blobs in particular — are left out of the SELECT entirely. The mapped
        # attribute honours ``referenced_as`` so it matches the key
        # ``to_records`` reads.
        if fields is not None:
            entity_attrs = attributes(self.entity_cls)
            cols = [
                getattr(
                    self.database_model_cls,
                    entity_attrs[attr].referenced_as or attr,
                )
                for attr in fields
            ]
            qs = qs.options(orm.load_only(*cols))

        # Build the filters from the criteria
        if criteria.children:
            qs = qs.filter(self._build_filters(criteria))

        # Apply the order by clause if present
        order_cols = []
        for order_col in order_by:
            col = getattr(self.database_model_cls, order_col.lstrip("-"))
            order_cols.extend(
                self._order_clauses(col.expression, order_col.startswith("-"))
            )

        # It is better to have explicitly order results, instead of relying on default
        #   db behavior. Postgresql and SQLite do not force ordering, but their result
        #   order is undefined. MSSQL does not support OFFSET/LIMIT without an ORDER BY clause.
        # So, we order by primary key ascending when there is no order specified.
        if not order_cols:
            entity_id_field = id_field(self.entity_cls)
            assert entity_id_field is not None
            assert entity_id_field.attribute_name is not None
            order_cols.append(
                getattr(self.database_model_cls, entity_id_field.attribute_name).asc()
            )

        qs = qs.order_by(*order_cols)
        qs = qs.limit(limit).offset(offset)

        # Return the results
        try:
            items = qs.all()
            if with_total:
                # Flat ``SELECT COUNT(*)`` over the same criteria — avoids the
                # subquery-wrapped count that ``Query.count()`` generates. Built
                # the same way as ``_count`` so the FROM/WHERE is explicit.
                count_q = conn.query(func.count()).select_from(self.database_model_cls)
                if criteria.children:
                    count_q = count_q.filter(self._build_filters(criteria))
                total = count_q.scalar() or 0
            else:
                # Caller only needs ``items`` (e.g. the outbox poll path); skip
                # the count round-trip entirely.
                total = len(items)
            result = ResultSet(offset=offset, limit=limit, total=total, items=items)
        except StaleDataError as exc:
            # ``autoflush`` emitted a pending version-guarded UPDATE before this
            # read, and a concurrent commit already advanced the version. That is
            # an optimistic-concurrency conflict, so surface it as
            # ``ExpectedVersionError`` for the version-retry path, matching
            # ``SADatabase.flush`` and the UnitOfWork commit.
            raise ExpectedVersionError(str(exc)) from None
        except Exception:  # logs any query failure, then re-raises
            logger.exception("repository.sqlalchemy.filter_failed")
            raise

        return result

    @override
    def insert(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        """Add a new record to the sqlalchemy database"""
        conn = typing.cast(Session, session)
        conn.add(model)
        if occ_trace.is_active() and _OCC_TRACE_ROWS in conn.info:
            # Keep the model, not its identifier: the database assigns an
            # ``Auto(increment=True)`` key only when the session flushes.
            conn.info.setdefault(_OCC_TRACE_CREATED, []).append(
                (self.schema_name, model)
            )
        return model

    def _inserted_in_transaction(
        self, session: Session, identifier: typing.Any
    ) -> bool:
        """Return whether ``session``'s transaction inserted the row with
        ``identifier`` while ``occ_trace`` was active."""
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
        """Add ``model`` as a new row unless another row holds one of its
        unique keys.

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
        """Write ``model`` over its stored row unless another row holds one of
        its unique keys, as :meth:`insert_if_absent` describes.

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
        """Run ``write`` and flush it inside a savepoint. Return ``False`` when
        the database rejects it and another row holds a unique key of
        ``model``."""
        self._begin_sqlite_transaction(session)
        # ``begin_nested`` flushes pending writes before it opens the
        # savepoint. Flush them here, so an error in an earlier write is
        # raised as it is and not taken for this row's key collision.
        self.provider.flush(session)
        try:
            with session.begin_nested():
                write()
                # Run the statement now, inside the savepoint, so a rejection
                # rolls back the savepoint and not the whole transaction.
                self.provider.flush(session)
        except IntegrityError:
            # The savepoint rolled back the insert, so the row with this key is
            # another transaction's and its updates are version-checked.
            created = session.info.get(_OCC_TRACE_CREATED)
            if created:
                created[:] = [entry for entry in created if entry[1] is not model]
            if not self._key_held_elsewhere(session, model):
                raise
            return False
        return True

    def _key_held_elsewhere(self, session: Session, model: typing.Any) -> bool:
        """Whether another row that ``session`` sees holds a unique key of
        ``model``."""
        criteria = _unique_key_criteria(self.entity_cls, self.database_model_cls, model)
        return criteria is not None and self.count(session, criteria) > 0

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

        Args:
            session: The session to write in.
            model: The model holding the new values.
            expected_version: The version the caller read, or ``None`` to skip
                the read-time version check.

        Raises:
            ObjectNotFoundError: No row has the model's identifier.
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

        for attribute in attributes(self.entity_cls):
            if attribute != id_attr and getattr(model, attribute) != getattr(
                db_item, attribute
            ):
                setattr(db_item, attribute, getattr(model, attribute))

        return model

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
        """Update all objects satisfying the criteria"""
        conn = typing.cast(Session, session)
        qs = conn.query(self.database_model_cls).filter(self._build_filters(criteria))
        # ``Query.update`` keys its values by column or column name.
        values_by_column: dict[typing.Any, typing.Any] = dict(values)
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
        """``ORDER BY`` clauses for one key that place NULLs the same way on
        every dialect: last ascending, first descending.

        SQLite, MySQL and SQL Server sort NULL as the smallest value, and MySQL
        and SQL Server have no ``NULLS LAST``, so a ``CASE`` on ``IS NULL``
        goes first for nullable columns there.
        """
        clauses = []
        if (
            col.nullable
            and self.provider._engine.dialect.name not in self._NULLS_LARGEST_DIALECTS
        ):
            is_null = case((col.is_(None), 1), else_=0)
            clauses.append(is_null.desc() if descending else is_null)
        clauses.append(col.desc() if descending else col)
        return clauses

    def _bounded_id_select(
        self, criteria: Q, limit: int, order_by: str | Sequence[str] | None
    ) -> tuple[typing.Any, typing.Any, typing.Any]:
        """Build ``(table, id_col, select-of-ids)`` for bounded id-subquery
        operations (:meth:`claim`, :meth:`claim_candidates`,
        :meth:`delete_top`).

        The returned ``select`` yields up to ``limit`` identifiers matching
        ``criteria`` in ``order_by`` order, one key or a list of keys
        (identifier-ascending when unspecified, keeping the bounded set
        deterministic). Callers wrap it:
        ``claim`` adds ``FOR UPDATE SKIP LOCKED`` under an ``UPDATE …
        RETURNING``; ``delete_top`` wraps it in ``DELETE … WHERE id IN (…)``.
        """
        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None
        id_attr = entity_id_field.attribute_name

        table = self.database_model_cls.__table__
        id_col = table.c[id_attr]

        order_cols = []
        for key in _order_keys(order_by):
            order_cols.extend(
                self._order_clauses(table.c[key.lstrip("-")], key.startswith("-"))
            )
        if not order_cols:
            # A deterministic order keeps the bounded set stable.
            order_cols.append(id_col.asc())

        inner = select(id_col)
        if criteria.children:
            inner = inner.where(self._build_filters(criteria))
        inner = inner.order_by(*order_cols).limit(limit)
        return table, id_col, inner

    def _sorts_before(
        self, left: typing.Any, right: typing.Any, keys: Sequence[str]
    ) -> typing.Any:
        """SQL expression that is true when row ``left`` sorts strictly before
        row ``right`` on ``keys``.

        ``left`` and ``right`` are the mapped class or aliases of it. A ``-``
        prefix sorts that key descending. NULL sorts as the largest value (last
        ascending, first descending), the same as :meth:`_order_clauses`.
        """
        table = self.database_model_cls.__table__
        before_clauses = []
        equal_so_far: list[typing.Any] = []
        for key in keys:
            name = key.lstrip("-")
            descending = key.startswith("-")
            left_col, right_col = getattr(left, name), getattr(right, name)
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
        """SQL expression that is true when ``row`` and ``other`` share a
        hold-back group: both match ``applies``, the ``group_by`` columns are
        equal, and both match the same lane."""
        # Through the provider's exact lookup, so the comparison is as
        # case-sensitive as a ``Q`` filter (MSSQL's default collation is not).
        clauses = []
        for column in hold_back.group_by:
            name, lookup_name = split_lookup_key(column)
            lookup = _sql_lookup(
                self.provider, lookup_name, name, getattr(row, column), other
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
        """SQL ``EXISTS`` that is true when the outer row must not be a claim
        candidate.

        It looks for an earlier holding row of the outer row's group that
        either does not match ``criteria`` (so this call cannot claim it) or
        sorts after the outer row in the claim order (so the outer row would
        be reached first). Either way the outer row would be held.
        """
        model = self.database_model_cls
        earlier = orm.aliased(model, name="hold_back_earlier")
        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None
        claim_order = _order_keys(order_by) or [entity_id_field.attribute_name]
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
        """Read one page of claim candidates for the portable claim path.

        The page leaves out every row that :meth:`_blocks_candidate` holds,
        the same filter the PostgreSQL statement applies. A held group's
        backlog then never fills a page, so a halted key costs no extra reads
        on SQLite, MySQL, MariaDB and SQL Server. The portable claim still
        checks each candidate, because another worker can claim an earlier
        row between this read and the claim.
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
        """Claim rows as :meth:`protean.infra.dao.DAO.claim` describes, in one
        ``UPDATE … RETURNING`` statement over a ``FOR UPDATE SKIP LOCKED``
        sub-select, with or without ``hold_back``. On a table with a
        ``_version`` column, the ``UPDATE`` advances it by one.

        Only PostgreSQL has both constructs, so only ``PostgresqlDatabase``
        declares ``NATIVE_CLAIM``, and every other dialect takes the portable
        claim. ADR-0013 shows the statement.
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
                    getattr(outside, id_col.name).not_in(candidate_ids),
                )
                .exists()
            )
            claimable = and_(id_col.in_(candidate_ids), ~held)

        values: dict[str, typing.Any] = dict(claim_fields)
        if "_version" in table.c:
            values["_version"] = table.c._version + 1
        stmt = update(table).where(claimable).values(**values).returning(table)

        conn = typing.cast(Session, session)
        try:
            # Core ``Row`` objects support attribute access by column name,
            # which is what ``to_entity`` (via ``getattr``) expects.
            rows = list(conn.execute(stmt).all())

            # ``RETURNING`` does not preserve the inner ``ORDER BY`` used to
            # select the top-N rows, so restore the requested order here.
            # Stable sorts from the last key to the first apply each key in its
            # own direction. The sort reads the column values, not the
            # entity's: an ``Auto`` id on an integer column is a ``str`` on the
            # entity, and ``"10"`` sorts before ``"2"``.
            for key in reversed(_order_keys(order_by)):
                rows.sort(
                    key=functools.partial(_null_aware_sort_key, key.lstrip("-")),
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

        return claimed

    @override
    def delete(self, session: SessionProtocol, model: typing.Any) -> typing.Any:
        """Delete the entity record in the database"""
        conn = typing.cast(Session, session)

        entity_id_field = id_field(self.entity_cls)
        assert entity_id_field is not None
        assert entity_id_field.attribute_name is not None

        # Fetch the record from database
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
        """Count rows matching ``criteria`` via ``SELECT COUNT(*)``.

        Avoids the wrapped subquery generated by ``query.count()`` on a
        full-entity query by using ``query(func.count())`` directly.
        """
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
        """Delete the records matching ``criteria``, or every record when
        ``criteria`` is ``None``."""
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
        """Bounded delete in a single ``DELETE … WHERE id IN (SELECT … LIMIT n)``
        statement.

        SQLAlchemy renders the inner ``LIMIT`` per dialect (PostgreSQL and
        SQLite ``LIMIT``, SQL Server ``OFFSET/FETCH`` or ``TOP``). MySQL and
        MariaDB reject a subquery that selects from the table being deleted,
        so ``MysqlDatabase`` does not declare ``BOUNDED_DELETE`` and takes the
        portable delete.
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
        """Run a raw query on the repository and return entity objects"""
        assert isinstance(query, str)

        try:
            results = typing.cast(Session, session).execute(text(query))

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
        """Check if the table exists in the database.

        Returns True if the table exists, False otherwise.
        """
        inspector = inspect(self.provider._engine)

        # Get the schema from the metadata, if any
        schema = self.provider._metadata.schema

        # Check if the table exists in the schema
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


class SADatabase(BaseDatabase, RawQueryDatabasePort):
    """Base database adapter for the SQLAlchemy dialects."""

    # Populated in ``__init__``; declared here so the type checkers see the
    # SQLAlchemy-specific engine/session state that the DAO reads back off the
    # provider.
    _engine: Engine
    _metadata: MetaData
    _session_factory: sessionmaker[Session]
    _scoped_session_cls: scoped_session[Session]
    _database_model_classes: dict[str, type]

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """SQLAlchemy providers support relational capabilities and migrations."""
        return DatabaseCapabilities.RELATIONAL | DatabaseCapabilities.SCHEMA_MIGRATIONS

    @override
    def _schema_migrator(self, directory: pathlib.Path) -> SchemaMigrator:
        """The Alembic-backed migrator, or the extra to install when Alembic is missing.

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
    def metadata(self) -> MetaData:
        """The SQLAlchemy ``MetaData`` holding every table this provider owns.

        It holds the table of every aggregate, entity and projection this
        provider owns, including Protean's ``outbox`` and ``processed_message``
        tables when the domain registers them for this provider. It holds no
        table for an event-sourced aggregate or its entities, a cache-backed
        projection, an abstract element, or an element assigned to another
        provider.

        Reading it builds the table definitions without connecting to the
        database, so it is safe to call before any table exists and after
        ``domain.drop_database()``. Call it after ``domain.init()``.

        The returned object is the provider's own ``MetaData``, the one the
        model classes are bound to. Callers must not add or remove tables.
        """
        for cls in self._owned_element_classes():
            self._register_table(cls)
        return self._metadata

    def _owned_element_classes(self) -> list[type]:
        """Every aggregate, entity and projection this provider owns.

        Reads the registry's raw element map, so Protean's internal aggregates
        (the per-provider outbox and ``processed_message``) are included.
        Abstract elements are left out: they are base classes and have no table.
        """
        elements = self.domain.registry._elements
        return [
            record.cls
            for element_type in ("AGGREGATE", "ENTITY", "PROJECTION")
            for record in elements.get(element_type, {}).values()
            if not record.cls.meta_.abstract and self.owns(record.cls)
        ]

    def _register_table(self, element_cls: type) -> None:
        """Make sure the table of ``element_cls`` is in ``self._metadata``."""
        # Reading ``_dao`` builds the model class, whose table joins
        # ``self._metadata`` on first construction.
        dao = self.domain.repository_for(element_cls)._dao
        table = getattr(dao.database_model_cls, "__table__", None)
        # The element's repository can resolve to a different provider instance
        # (one built outside ``domain.databases``) whose models carry no table
        # or are bound to another ``MetaData``; those tables are not this
        # provider's to list.
        if not isinstance(table, Table) or table.metadata is not self._metadata:
            return
        if table.key in self._metadata.tables:
            return
        # A drop clears the metadata while the cached model classes stay bound
        # to their tables, so the next read must put each table back. The same
        # ``Table`` object goes back, not a copy: the models, and Alembic's
        # comparison, use that object. ``MetaData.clear()`` also empties the
        # foreign-key and sequence registries, which ``_add_table`` leaves
        # empty; Protean's model tables declare neither.
        self._metadata._add_table(table.name, table.schema, table)

    # Config keys that describe the provider rather than the SQLAlchemy engine.
    # Everything else in ``config`` is forwarded to ``create_engine`` as a
    # keyword argument, so a provider that adds a config key of its own has to
    # add it here too or ``create_engine`` rejects it.
    _NON_ENGINE_CONN_KEYS: ClassVar[frozenset[str]] = frozenset(
        {"provider", "database_uri", "schema", "managed"}
    )

    def _model_type_options(self) -> dict[str, typing.Any]:
        """Provider-specific knobs the model builder reads when mapping columns.

        Carried onto every constructed model class as ``_type_options``, so
        column mapping can see provider config without reaching back through the
        engine. Empty for providers that need none.
        """
        return {}

    def _additional_engine_args(self) -> dict[str, typing.Any]:
        """Construct additional arguments for the engine"""
        extra_args = self._get_database_specific_engine_args()

        # Explicit database-specific arguments can override defaults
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
        """Initialize and maintain Engine"""
        super().__init__(name, domain, config)

        self._engine = create_engine(
            self._engine_url(),
            json_serializer=_custom_json_dumps,
            **self._additional_engine_args(),
        )

        _install_query_timing(self._engine)

        # Use `schema` value if specified as part of the conn info. Otherwise, construct
        #   and use default schema name as `DB`_schema.
        schema = (
            self.config["schema"]
            if "schema" in self.config
            else self._get_default_schema(self.database_type)
        )

        self._metadata = MetaData(schema=schema)

        # A temporary cache of already constructed model classes
        self._database_model_classes: dict[str, type] = {}

        # Cache the session factory and scoped session so they are created once
        # per provider, not on every get_session() call.
        kwargs = self._get_database_specific_session_args()
        self._session_factory = orm.sessionmaker(
            bind=self._engine, expire_on_commit=False, **kwargs
        )
        self._scoped_session_cls = orm.scoped_session(self._session_factory)

    def _engine_url(self) -> URL:
        """The URL the engine is built from: ``database_uri`` as configured."""
        return make_url(self.config["database_uri"])

    @abstractmethod
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        """Supplies additional database-specific arguments to SQLAlchemy Engine.

        Return: a dictionary with database-specific SQLAlchemy Engine arguments.
        """

    @abstractmethod
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Set Database specific session parameters.

        Depending on the database in use, this method supplies
        additional arguments while constructing sessions.

        Return: a dictionary with additional arguments and values.
        """

    @override
    def get_session(self) -> typing.Any:
        """Return this provider's scoped session registry, with a transaction
        open on the calling thread's session.

        It begins the transaction only when none is open, so a second call
        inside one transaction returns the same transaction. The session
        records the rows its updates version-check, so `commit` and `flush`
        report their outcome to ``occ_trace``.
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
        """Execute connection statements depending on the database in use.

        Each database has a unique set of commands and associated format to control
        connection-related parameters. Since we use SQLAlchemy, statements should
        be run dynamically based on the database in use.

        Arguments:
        * conn: An active connection object to the database

        Return: None
        """

    @override
    def get_connection(self, session_cls: typing.Any = None) -> typing.Any:
        """Create the connection to the Database instance"""
        # If this connection has to be created within an existing session,
        #   ``session_cls`` will be provided as an argument.
        #   Otherwise, use the scoped session registry. ``get_session()``
        #   would begin a transaction a raw read or a ``ping`` has no use for.
        if session_cls is None:
            session_cls = self._scoped_session_cls

        conn = session_cls()
        conn = self._execute_database_specific_connection_statements(conn)

        return conn

    @override
    def new_session(self) -> Session:
        """A new session with an open transaction.

        The session comes from the session factory, outside the scoped
        session registry, so it shares no state with a session a Unit of Work
        holds and sees only committed data.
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

        While ``occ_trace`` is active, a commit records ``committed`` for each
        row the session's updates version-checked.

        Raises:
            ExpectedVersionError: A concurrent commit advanced the version of a
                row this session updates.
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
        """Roll back ``session``."""
        conn = typing.cast(Session, session)
        conn.info.pop(_OCC_TRACE_ROWS, None)
        conn.info.pop(_OCC_TRACE_CREATED, None)
        conn.rollback()

    @override
    def flush(self, session: SessionProtocol) -> None:
        """Run the pending writes inside the current transaction, without
        committing.

        After it returns, a saved parent row exists for the child inserts that
        reference it, and a database-assigned ``Auto(increment=True)`` key is
        set on the model.

        Raises:
            ExpectedVersionError: The flush hit an optimistic-concurrency
                conflict, such as a row whose version a concurrent commit
                already advanced.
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
        """Whether a ``SELECT 1`` on the session from `get_connection()` succeeds."""
        conn = None
        try:
            conn = self.get_connection()
            conn.execute(text("SELECT 1"))
            return True
        except DatabaseError:
            # Redact credentials from the URI before logging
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
        """Delete every row from the provider's tables."""
        # Discard any active Unit of Work FIRST. A leaked in-progress UoW can hold
        # row locks from a flushed write; the delete-all below would block on those
        # locks, and the rollback that frees them would be unreachable — a
        # self-deadlock. Rolling back first releases the locks before we delete.
        if current_uow and current_uow.in_progress:
            current_uow.rollback()

        conn = self._engine.connect()
        try:
            transaction = conn.begin()

            if self.database_type == SqliteDatabase.database_type:
                conn.execute(text("PRAGMA foreign_keys = OFF;"))

            for table in self._metadata.sorted_tables:
                conn.execute(table.delete())

            if self.database_type == SqliteDatabase.database_type:
                conn.execute(text("PRAGMA foreign_keys = ON;"))

            transaction.commit()
        finally:
            conn.close()

    @override
    def health(self) -> DatabaseHealth:
        """The health record, with the engine's ``QueuePool`` counters.

        ``pool`` is ``None`` without an engine, or when the engine's pool is
        not a ``QueuePool``, such as the ``SingletonThreadPool`` an in-memory
        SQLite database uses.
        """
        return DatabaseHealth(pool=self._pool_stats())

    def _pool_stats(self) -> PoolStats | None:
        if not hasattr(self, "_engine") or self._engine is None:
            return None
        return queue_pool_stats(self._engine)

    @override
    def close(self) -> None:
        """Close the provider and clean up all connections.

        Removes the scoped session (closing the underlying session and discarding
        it from the registry), then disposes of the SQLAlchemy engine which closes
        all connections in the pool and frees up database resources.
        """
        if hasattr(self, "_scoped_session_cls") and self._scoped_session_cls:
            self._scoped_session_cls.remove()
        if hasattr(self, "_engine") and self._engine:
            self._engine.dispose()

    @override
    def create_schema(self) -> None:
        """Create every table in the provider's metadata that does not exist."""
        metadata = self.metadata

        # Create all tables in a single transaction
        conn = self._engine.connect()
        try:
            transaction = conn.begin()
            metadata.create_all(conn)
            transaction.commit()
        finally:
            conn.close()

    @override
    def drop_schema(self) -> None:
        """Drop every table in the provider's metadata and forget them."""
        # Drop all tables in a single transaction
        conn = self._engine.connect()
        try:
            transaction = conn.begin()
            self._metadata.drop_all(conn)
            transaction.commit()
        finally:
            conn.close()

        self._metadata.clear()

    @override
    def model_for(
        self,
        entity_cls: "type[BaseEntity | BaseProjection]",
        model_cls: type[BaseDatabaseModel] | None = None,
    ) -> type[DatabaseModelPort]:
        """The SQLAlchemy model for `entity_cls`, decorating `model_cls` when given."""
        if model_cls is None:
            return self._build_model(entity_cls)
        return self._decorate_model(entity_cls, model_cls)

    def _decorate_model(
        self, entity_cls: typing.Any, database_model_cls: typing.Any
    ) -> type:
        schema_name = database_model_cls.derive_schema_name()
        cache_key = _fully_qualified_name(entity_cls)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            return self._database_model_classes[cache_key]

        # ``Domain.init()`` runs the same check, but an element registered
        # after it, or a domain that never calls it, reaches this point first.
        _refuse_unstorable_identity(entity_cls, self)

        # If `database_model_cls` is already subclassed from SqlAlchemyModel,
        #   this method call is a no-op
        if issubclass(database_model_cls, SqlalchemyModel):
            # ``database_model_cls`` is an untyped (``Any``) parameter; the
            # ``issubclass`` guard establishes it is a class at runtime.
            return typing.cast(type, database_model_cls)
        else:
            # Strip out `Column` attributes from the model class
            # Create a deep copy to make this work
            # https://stackoverflow.com/a/62528033/1858466
            columns = copy.deepcopy(
                {
                    key: value
                    for key, value in vars(database_model_cls).items()
                    if isinstance(value, Column)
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
                and not isinstance(value, Column)
            }

            # Add the earlier copied columns to the custom attributes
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
                }
            )
            # User class is in the MRO; custom methods/properties resolve via standard Python MRO
            decorated_database_database_model_cls = type(
                database_model_cls.__name__,
                (SqlalchemyModel, database_model_cls),
                custom_attrs,
            )

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = (
                decorated_database_database_model_cls
            )

            return decorated_database_database_model_cls

    def _build_model(self, entity_cls: typing.Any) -> type:
        """Return a fully-baked Model class for a given Entity class"""
        database_model_cls = None
        cache_key = _fully_qualified_name(entity_cls)

        # Return the model class if it was already seen/decorated
        if cache_key in self._database_model_classes:
            database_model_cls = self._database_model_classes[cache_key]
        else:
            _refuse_unstorable_identity(entity_cls, self)

            # Construct a new Meta object with existing values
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
            }
            # Auto-generated model; no user-defined attributes to carry over
            database_model_cls = type(
                entity_cls.__name__ + "Model", (SqlalchemyModel,), attrs
            )

            # Memoize the constructed model class
            self._database_model_classes[cache_key] = database_model_cls

        # Set Entity Class as a class level attribute for the Model, to be able to reference later.
        return database_model_cls

    @override
    def dao_for(self, entity_cls: typing.Any, model_cls: typing.Any) -> "SADAO":
        """Return the adapter DAO for ``entity_cls`` and its model class."""
        return SADAO(self, entity_cls, model_cls)

    @override
    def raw(self, query: typing.Any, data: typing.Any = None) -> typing.Any:
        """Run raw query on Provider"""
        if data is None:
            data = {}
        assert isinstance(query, str)
        assert isinstance(data, dict)

        conn = self.get_connection()
        try:
            result = conn.execute(text(query), data)
            return result
        finally:
            if not current_uow:  # If not in a UoW, we need to close the connection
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
    """The error importing ``module`` raises, or ``None`` when it imports.

    A driver can be installed and still fail to import: psycopg 3 without its
    binary package or a system ``libpq``, pyodbc without unixODBC. So this
    imports the module, which catches a driver that is installed but fails to
    load.
    """
    try:
        importlib.import_module(module)
    except ImportError as exc:
        return exc
    return None


def _postgresql_driver_import_error(driver: str) -> ImportError | None:
    """The error importing the PostgreSQL ``driver`` raises, or ``None``."""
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
        """PostgreSQL supports relational capabilities and migrations, plus native JSON and arrays.

        It also claims rows in one statement (``NATIVE_CLAIM``), deletes up to
        ``limit`` rows in one statement (``BOUNDED_DELETE``), and leaves held
        rows out of a claim's candidates (``FILTERED_CLAIM_CANDIDATES``).
        """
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
        """Supplies additional database-specific arguments to SQLAlchemy Engine.

        Return: a dictionary with database-specific SQLAlchemy Engine arguments.
        """
        return dict(POSTGRESQL_ENGINE_DEFAULTS)

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Set Database specific session parameters.

        Depending on the database in use, this method supplies
        additional arguments while constructing sessions.

        Return: a dictionary with additional arguments and values.
        """
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at the default read-committed level (not AUTOCOMMIT), and autoflush
        # lets a read see the UoW's own pending writes, deferred within that
        # transaction and rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        """Execute connection statements depending on the database in use.
        Overridden implementation for PostgreSQL.
        Arguments:
        * conn: An active connection object to the database

        Return: Updated connection object
        """
        return conn


class SqliteDatabase(SADatabase):
    database_type = "sqlite"

    @property
    @override
    def capabilities(self) -> DatabaseCapabilities:
        """SQLite supports relational capabilities and migrations.

        It also deletes up to ``limit`` rows in one statement
        (``BOUNDED_DELETE``) and leaves held rows out of a claim's candidates
        (``FILTERED_CLAIM_CANDIDATES``).
        """
        return (
            DatabaseCapabilities.RELATIONAL
            | DatabaseCapabilities.SCHEMA_MIGRATIONS
            | DatabaseCapabilities.BOUNDED_DELETE
            | DatabaseCapabilities.FILTERED_CLAIM_CANDIDATES
            | DatabaseCapabilities.INSERT_IF_ABSENT
        )

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        """Supplies additional database-specific arguments to SQLAlchemy Engine.

        Return: a dictionary with database-specific SQLAlchemy Engine arguments.
        """
        return {}

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Set Database specific session parameters.

        Depending on the database in use, this method supplies
        additional arguments while constructing sessions.

        Return: a dictionary with additional arguments and values.
        """
        return {}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        """Execute connection statements depending on the database in use.
        Overridden implementation for SQLite.

        Arguments:
        * conn: An active connection object to the database

        Return: Updated connection object
        """
        conn.execute(text("PRAGMA case_sensitive_like = ON;"))

        return conn


def _alembic_extra(database: str) -> str:
    """The extra that installs Alembic for ``database``.

    Each SQLAlchemy database has an extra of the same name, and every one of them
    installs Alembic. A database outside that set gets the package name.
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
        """MSSQL supports relational capabilities and migrations, plus native JSON and arrays.

        It also deletes up to ``limit`` rows in one statement
        (``BOUNDED_DELETE``) and leaves held rows out of a claim's candidates
        (``FILTERED_CLAIM_CANDIDATES``).
        """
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
        """Supplies additional database-specific arguments to SQLAlchemy Engine.

        Return: a dictionary with database-specific SQLAlchemy Engine arguments.
        """
        return {
            "pool_size": 5,
            "max_overflow": 10,
            "pool_pre_ping": True,
            "pool_recycle": 1800,
        }

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Set Database specific session parameters.

        Depending on the database in use, this method supplies
        additional arguments while constructing sessions.

        Return: a dictionary with additional arguments and values.
        """
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at the default read-committed level (not AUTOCOMMIT), and autoflush
        # lets a read see the UoW's own pending writes, deferred within that
        # transaction and rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        """Execute connection statements depending on the database in use.
        Overridden implementation for SQL Server.

        Arguments:
        * conn: An active connection object to the database

        Return: Updated connection object
        """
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
        """MySQL supports relational capabilities and migrations, plus native JSON.

        MySQL 8 has a real JSON type. It has no array type, so ``NATIVE_ARRAY``
        is not declared and a list column is stored as JSON. It leaves held rows
        out of a claim's candidates (``FILTERED_CLAIM_CANDIDATES``).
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

        Absence, then type. ``_additional_engine_args`` reads it as
        ``dict(value or {})``, which turns ``False``, ``0`` and ``""`` into an
        empty mapping and accepts them in silence, while the same mistake
        spelled truthily raises out of ``dict()`` with the driver's own
        message. Turning a setting off is the likelier thing to write than
        turning it on, so the falsy shapes are the ones that most need naming.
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
        """The configured collation, checked against the pinned charset.

        ``None`` when none is configured: the two servers spell the default
        differently, so it is chosen from the live dialect instead.

        MySQL names a collation after the charset it belongs to, and rejects a
        mismatched pair at ``CREATE TABLE`` with "COLLATION ... is not valid for
        CHARACTER SET ...". Checking the prefix names the config key instead.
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
        """The default spelled the way the server being talked to spells it.

        Read off the dialect rather than the URI scheme: SQLAlchemy keeps
        ``dialect.name`` as ``mysql`` for a ``mysql+pymysql://`` URI pointed at
        a MariaDB server, and sets ``_is_mariadb`` once it has connected. A
        ``mariadb+pymysql://`` URI is known from the start.
        """
        dialect = self._engine.dialect
        if dialect.name == "mariadb" or getattr(dialect, "_is_mariadb", False):
            return _MARIADB_DEFAULT_COLLATION
        return _MYSQL_DEFAULT_COLLATION

    @override
    def _model_type_options(self) -> dict[str, typing.Any]:
        return {"collation": self.collation}

    @override
    def _get_database_specific_engine_args(self) -> dict[str, typing.Any]:
        """Supplies additional database-specific arguments to SQLAlchemy Engine.

        Return: a dictionary with database-specific SQLAlchemy Engine arguments.
        """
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
            # PyMySQL's default charset has varied across releases; pinning it
            # here keeps 4-byte characters working regardless of the driver and
            # server defaults. ``_additional_engine_args`` reasserts it after
            # the caller's own ``connect_args`` are merged in.
            "connect_args": {"charset": self.charset},
        }

    @override
    def _additional_engine_args(self) -> dict[str, typing.Any]:
        """Merge the caller's ``connect_args`` instead of letting them replace.

        The shared implementation overlays every unrecognised ``config`` key
        onto the defaults, so a caller passing ``connect_args`` of their own
        replaced this provider's whole dict and took ``charset`` with it. That
        silently restored the 4-byte-character failure the pinned charset
        exists to prevent, and nothing raised. Their keys still win on
        everything else; only ``charset`` is reasserted.
        """
        extra_args = super()._additional_engine_args()
        connect_args = dict(extra_args.get("connect_args") or {})
        connect_args["charset"] = self.charset
        extra_args["connect_args"] = connect_args
        return extra_args

    @override
    def _get_database_specific_session_args(self) -> dict[str, typing.Any]:
        """Set Database specific session parameters.

        Depending on the database in use, this method supplies
        additional arguments while constructing sessions.

        Return: a dictionary with additional arguments and values.
        """
        # ADR-0027: the Unit of Work is one real database transaction. The engine
        # runs at READ COMMITTED (not AUTOCOMMIT), and autoflush lets a read see
        # the UoW's own pending writes, deferred within that transaction and
        # rolled back with it.
        return {"autoflush": True}

    @override
    def _execute_database_specific_connection_statements(
        self, conn: typing.Any
    ) -> typing.Any:
        """Execute connection statements depending on the database in use.
        Overridden implementation for MySQL and MariaDB.

        Arguments:
        * conn: An active connection object to the database

        Return: Updated connection object
        """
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
    """Base class with default implementation of expression construction"""

    def __init__(
        self,
        source: typing.Any,
        target: typing.Any,
        *,
        database_model_cls: type[DatabaseModelPort] | None = None,
    ) -> None:
        """Source is the column name (LHS) and target the value (RHS) of the
        comparison."""
        self.source, self.target = source, target
        self.database_model_cls = database_model_cls

    def process_source(self) -> typing.Any:
        """Return source with transformations, if any"""
        source_col = getattr(self.database_model_cls, self.source)
        return source_col

    def process_target(self) -> typing.Any:
        """Return target with transformations, if any.

        An :class:`~protean.utils.query.F` target is resolved to the referenced
        column on the same table, so the comparison renders as a SQL
        column-to-column predicate rather than a bind parameter.
        """
        if isinstance(self.target, F):
            return getattr(self.database_model_cls, self.target.name)
        return self.target

    def as_expression(self) -> typing.Any:
        """The SQLAlchemy expression for this comparison."""
        lookup_func = getattr(self.process_source(), operators[self.lookup_name])
        return lookup_func(self.process_target())


@SADatabase.register_lookup
class Exact(DefaultLookup):
    """Exact Match Query"""

    lookup_name = "exact"


@SADatabase.register_lookup
class IExact(DefaultLookup):
    """Exact Case-Insensitive Match Query"""

    lookup_name = "iexact"


@SADatabase.register_lookup
class Contains(DefaultLookup):
    """Exact Contains Query"""

    lookup_name = "contains"


@SADatabase.register_lookup
class IContains(DefaultLookup):
    """Case-Insensitive Contains Query"""

    lookup_name = "icontains"

    @override
    def process_target(self) -> typing.Any:
        """Return target in lowercase"""
        assert isinstance(self.target, str)
        return f"%{super().process_target()}%"


@SADatabase.register_lookup
class Startswith(DefaultLookup):
    """Exact Contains Query"""

    lookup_name = "startswith"


@SADatabase.register_lookup
class Endswith(DefaultLookup):
    """Exact Contains Query"""

    lookup_name = "endswith"


@SADatabase.register_lookup
class GreaterThan(DefaultLookup):
    """Greater than Query"""

    lookup_name = "gt"


@SADatabase.register_lookup
class GreaterThanOrEqual(DefaultLookup):
    """Greater than or Equal Query"""

    lookup_name = "gte"


@SADatabase.register_lookup
class LessThan(DefaultLookup):
    """Less than Query"""

    lookup_name = "lt"


@SADatabase.register_lookup
class LessThanOrEqual(DefaultLookup):
    """Less than or Equal Query"""

    lookup_name = "lte"


@SADatabase.register_lookup
class In(DefaultLookup):
    """In Query"""

    lookup_name = "in"

    @override
    def process_target(self) -> typing.Any:
        """Ensure target is a list or tuple"""
        assert isinstance(self.target, (list, tuple))
        return super().process_target()


@SADatabase.register_lookup
class Any(DefaultLookup):
    """typing.Any Query"""

    lookup_name = "any"


@SADatabase.register_lookup
class Overlap(DefaultLookup):
    """Overlap Query"""

    lookup_name = "overlap"


@SADatabase.register_lookup
class IsNull(DefaultLookup):
    """IS NULL / IS NOT NULL Query.

    ``Q(field__isnull=True)`` emits ``field IS NULL``;
    ``Q(field__isnull=False)`` emits ``field IS NOT NULL``.
    """

    lookup_name = "isnull"

    @override
    def as_expression(self) -> typing.Any:
        source_col = self.process_source()
        return source_col.is_(None) if self.target else source_col.isnot(None)


class MSSQLStringLookupMixin:
    """Mixin to add MSSQL case-sensitive collation support to string lookups"""

    if TYPE_CHECKING:
        # This mixin is only ever combined with ``DefaultLookup`` subclasses (see
        # the ``MSSQL*`` lookups below), which supply these attributes at
        # runtime. Declared here so the mixin's own methods type-check.
        source: typing.Any
        database_model_cls: type[DatabaseModelPort] | None

    def _is_string_type(self, column: typing.Any) -> bool:
        """Check if the column type is a string-based type"""
        if not hasattr(column, "type"):
            return False

        column_type = column.type

        # Check for SQLAlchemy string types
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

        # Also check for our custom MSSQLJSON type which is string-based for collation purposes
        if isinstance(column_type, MSSQLJSON):
            return True

        return isinstance(column_type, string_types)

    def process_source(self) -> typing.Any:
        """Return source column with case-sensitive collation applied only for string types"""
        source_col = getattr(self.database_model_cls, self.source)

        # Only apply collation to string/text columns
        if self._is_string_type(source_col):
            return source_col.collate("Latin1_General_CS_AS")

        # For non-string types, return the column as-is
        return source_col


@MssqlDatabase.register_lookup
class MSSQLExact(MSSQLStringLookupMixin, DefaultLookup):
    """Case-sensitive exact match query for MSSQL using CS/BIN collation"""

    lookup_name = "exact"

    @override
    def as_expression(self) -> typing.Any:
        """Build the expression with case-sensitive collation for string fields only"""
        return self.process_source() == self.process_target()


@MssqlDatabase.register_lookup
class MSSQLContains(MSSQLStringLookupMixin, DefaultLookup):
    """Case-sensitive contains query for MSSQL using CS/BIN collation"""

    lookup_name = "contains"

    @override
    def as_expression(self) -> typing.Any:
        """Build the contains expression with case-sensitive collation for string fields only"""
        return self.process_source().contains(self.process_target())


@MssqlDatabase.register_lookup
class MSSQLStartswith(MSSQLStringLookupMixin, DefaultLookup):
    """Case-sensitive startswith query for MSSQL using CS/BIN collation"""

    lookup_name = "startswith"

    @override
    def as_expression(self) -> typing.Any:
        """Build the startswith expression with case-sensitive collation for string fields only"""
        return self.process_source().startswith(self.process_target())


@MssqlDatabase.register_lookup
class MSSQLEndswith(MSSQLStringLookupMixin, DefaultLookup):
    """Case-sensitive endswith query for MSSQL using CS/BIN collation"""

    lookup_name = "endswith"

    @override
    def as_expression(self) -> typing.Any:
        """Build the endswith expression with case-sensitive collation for string fields only"""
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
