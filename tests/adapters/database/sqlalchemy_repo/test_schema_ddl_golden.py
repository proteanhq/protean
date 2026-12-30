"""The DDL the SQLAlchemy providers emit, pinned against a committed golden file.

Each case registers a set of elements in a memory-backed domain. For every
SQLAlchemy dialect, the test builds a provider on its own. The provider
constructs the model class of each element. A provider built that way skips the
liveness check and needs no server. The test records the ``CREATE TABLE``, every ``CREATE INDEX`` and every
raw ``after_create`` DDL that the table would emit, compiled for that dialect.
Where building the model raises,
the test records the exception type and message instead, so the key-column
guards are pinned too.

Any change to the emitted schema fails the comparison with the golden file.
To regenerate the file after a deliberate schema change, run this module with
``PROTEAN_REGEN_DDL_GOLDEN=1`` and review the diff of ``ddl_golden.json``.
"""

import datetime
import decimal
import importlib.util
import itertools
import json
import os
import re
import uuid
from pathlib import Path
from typing import Annotated, Any

import pytest
from sqlalchemy import Column, create_mock_engine
from sqlalchemy import Integer as SAInteger
from sqlalchemy import String as SAString

from protean import Aggregate, DatabaseModel, Domain, Entity, Index, Q, ValueObject
from protean.adapters.database.sqlalchemy import (
    MssqlDatabase,
    MysqlDatabase,
    PostgresqlDatabase,
    SqliteDatabase,
    render_index_ddl,
)
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import (
    Dict,
    List,
    Text,
    ValueObjectList,
    auto,
    field,
)
from protean.fields import ValueObject as ValueObjectField
from tests.conformance.database import (
    test_complex_fields,
    test_datetime_offsets,
    test_filtering,
    test_native_array,
    test_native_json,
    test_ordering,
    test_value_objects,
)
from tests.repository import elements as repository_elements
from tests.shared import MARIADB_URI, MSSQL_URI, MYSQL_URI, POSTGRES_URI
from tests.support.ddl import unquoted_collations

from . import test_choices_column_mapping, test_mysql_column_mapping
from .mssql import elements as mssql_elements
from .postgresql import elements as postgresql_elements

pytestmark = pytest.mark.no_test_domain

GOLDEN_FILE = Path(__file__).with_name("ddl_golden.json")
REGENERATE = os.environ.get("PROTEAN_REGEN_DDL_GOLDEN") == "1"

# Dialect name, provider class, URI, and the DBAPI modules the provider can
# import. The dialect runs when any one of them is installed.
DIALECTS = [
    ("sqlite", SqliteDatabase, "sqlite://", ("sqlite3",)),
    ("postgresql", PostgresqlDatabase, POSTGRES_URI, ("psycopg", "psycopg2")),
    ("mssql", MssqlDatabase, MSSQL_URI, ("pyodbc",)),
    ("mysql", MysqlDatabase, MYSQL_URI, ("pymysql",)),
    ("mariadb", MysqlDatabase, MARIADB_URI, ("pymysql",)),
]


_counter = itertools.count(1)


def next_int():
    return next(_counter)


class Measure(ValueObject):
    amount: float | None = None
    unit: str | None = field(max_length=10, default=None)


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


type Text20 = Annotated[str, field(max_length=20)]


class Catalogue(Aggregate):
    """One column of every kind the model builder maps."""

    title: str = field(max_length=100)
    slug: str | None = field(max_length=60, unique=True, default=None)
    summary: str | None = None
    unbounded: str | None = field(max_length=None, default=None)
    pages: int | None = None
    rating: float | None = None
    active: bool = True
    published_on: datetime.date | None = None
    published_at: datetime.datetime | None = None
    price: decimal.Decimal | None = field(precision=10, scale=2, default=None)
    attributes: dict[str, Any] | list[Any] = field(default_factory=dict)
    tags: list[Any] = field(default_factory=list)
    labels: list[Text20] = field(default_factory=list)
    counts: list[int] = field(default_factory=list)
    plain_counts: list[int] = field(default_factory=list)
    blobs: List(content_type=Dict())
    measures: list[Measure] = field(default_factory=list)
    ratings: list[float] = field(default_factory=list)
    legacy_measures = ValueObjectList(content_type=ValueObjectField(Measure))
    pickled_measures = ValueObjectList(
        content_type=ValueObjectField(Measure), pickled=True
    )
    legacy_names = ValueObjectList(content_type=str)
    external_id: str | None = None
    status: str | None = field(max_length=10, choices=["open", "closed"], default=None)
    level: int | None = field(choices=[1, 2, 3], default=None)
    bare_list: list[Any] | None = None
    measure_obj: Measure | None = None
    # The golden file pins the column order: the identifier, then the address.
    id: uuid.UUID = auto(identifier=True)
    address: Address | None = None


class Shelf(Aggregate):
    """An aggregate whose entities carry reference columns."""

    name: str | None = field(max_length=50, default=None)
    books: list["Book"] = field(default_factory=list)
    label: "Label | None" = None


class Book(Entity, part_of=Shelf, indexes=[Index("shelf_id")]):
    title: str | None = field(max_length=100, default=None)
    published_at: datetime.datetime


class Label(Entity, part_of=Shelf):
    text: str | None = field(max_length=30, default=None)


class KeyedByString(Aggregate):
    code: str = field(identifier=True, max_length=20)
    name: str | None = field(max_length=50, default=None)


class UnboundedUnique(Aggregate):
    handle: Text(unique=True)


class WideUnique(Aggregate):
    handle: str | None = field(max_length=1000, unique=True, default=None)


class UniqueLabels(Aggregate):
    labels: list[Any] = field(unique=True, default_factory=list)


class PickledKey(Aggregate):
    measures = ValueObjectList(
        content_type=ValueObjectField(Measure), pickled=True, unique=True
    )


INDEXED_JOB_INDEXES = [
    Index(
        "status",
        "priority",
        desc=("priority",),
        where=Q(status__in=["pending", "failed"]),
        name="ix_job_active",
    ),
    Index(
        "status",
        where=Q(status="failed") | ~Q(priority__gt=3),
        name="ix_job_failed_or_low",
    ),
    Index("message_id", unique=True),
    Index("correlation_id", include=("note",)),
]

INDEXED_JOB_RAW_INDEXES = [
    Index.from_sql("postgresql", "CREATE INDEX ix_job_pg ON indexed_job (note)"),
    Index.from_sql("sqlite", "CREATE INDEX ix_job_lite ON indexed_job (note)"),
    Index.from_sql("mssql", "CREATE INDEX ix_job_ms ON indexed_job (note)"),
    Index.from_sql("mysql", "CREATE INDEX ix_job_my ON indexed_job (note)"),
]


class IndexedJob(Aggregate, indexes=INDEXED_JOB_INDEXES):
    status: str = field(max_length=32, default="pending")
    priority: int = 0
    message_id: str | None = field(max_length=64, default=None)
    correlation_id: str | None = field(max_length=64, default=None)
    note: str | None = field(max_length=200, default=None)


class IndexedJobModel(
    DatabaseModel, part_of=IndexedJob, indexes=INDEXED_JOB_RAW_INDEXES
):
    pass


SIZED_KEYS_INDEXES = [
    Index("flag", "count", "ratio", "day", "at", "amount", "loose_amount", "code"),
    Index("id", "code"),
    Index("address__city"),
]


class SizedKeys(Aggregate, indexes=SIZED_KEYS_INDEXES):
    """Fixed-width and bounded columns, which fit InnoDB's key cap."""

    flag: bool | None = None
    count: int | None = None
    ratio: float | None = None
    day: datetime.date | None = None
    at: datetime.datetime | None = None
    amount: decimal.Decimal | None = field(precision=12, scale=3, default=None)
    loose_amount: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    code: str | None = field(max_length=100, default=None)
    id: uuid.UUID = auto(identifier=True)
    address: Address | None = None


class StringSizedKeys(Aggregate, indexes=SIZED_KEYS_INDEXES):
    """``SizedKeys`` with a ``str`` identifier, under the same table name."""

    flag: bool | None = None
    count: int | None = None
    ratio: float | None = None
    day: datetime.date | None = None
    at: datetime.datetime | None = None
    amount: decimal.Decimal | None = field(precision=12, scale=3, default=None)
    loose_amount: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    code: str | None = field(max_length=100, default=None)
    id: str = auto(identifier=True)
    address: Address | None = None


class StringSizedKeysModel(
    DatabaseModel, part_of=StringSizedKeys, schema_name="sized_keys"
):
    pass


class UnsizedDecimalKey(Aggregate, indexes=[Index("amount")]):
    """A ``Decimal`` with no ``precision`` and ``scale``, which some dialects refuse."""

    amount: decimal.Decimal | None = None


class JsonKey(Aggregate, indexes=[Index("tags")]):
    tags: list[Any] = field(default_factory=list)


class TextKey(Aggregate, indexes=[Index("body")]):
    body: Text()


class WideKey(Aggregate, indexes=[Index("first", "second")]):
    first: str | None = field(max_length=700, default=None)
    second: str | None = field(max_length=100, default=None)


class VOListKey(Aggregate, indexes=[Index("measures")]):
    measures = ValueObjectList(content_type=ValueObjectField(Measure))


class PickledVOListKey(Aggregate, indexes=[Index("measures")]):
    measures = ValueObjectList(content_type=ValueObjectField(Measure), pickled=True)


class Ticket(Aggregate, indexes=[Index("subject", "body")]):
    subject: str | None = field(max_length=100, default=None)
    body: str | None = field(max_length=500, default=None)


class TicketModel(DatabaseModel, part_of=Ticket):
    subject = Column(SAString(80))
    __table_args__ = {"comment": "tickets"}


class Counter(Aggregate):
    """Takes its identity from the domain's ``identity_type``."""

    total: int | None = None


class CounterWithIndex(Aggregate, indexes=[Index("id", "total")]):
    """``Counter`` with an index on its identifier, under the same table name."""

    total: int | None = None


class CounterWithIndexModel(
    DatabaseModel, part_of=CounterWithIndex, schema_name="counter"
):
    pass


class CounterWithItems(Aggregate):
    items: list["CounterItem"] = field(default_factory=list)


class CounterItem(Entity, part_of=CounterWithItems):
    amount: int | None = None


class IntegerKeyed(Aggregate):
    code: int = field(identifier=True)


class ModelledCounter(Aggregate):
    total: int | None = None


class ModelledCounterModel(DatabaseModel, part_of=ModelledCounter):
    id = Column(SAInteger, primary_key=True)


class StringIdInIntegerDomain(Aggregate):
    ref: str = field(identifier=True, max_length=255)


class Money(ValueObject):
    amount: float
    currency: str | None = field(max_length=3, default=None)


class Price(ValueObject):
    money: Money
    label: str | None = field(max_length=20, default=None)


class Invoice(Aggregate):
    id: uuid.UUID = auto(identifier=True)
    discount: Money | None = None
    total: Money
    price: Price | None = None
    list_price: Price


class Phone(ValueObject):
    country_code: str = field(max_length=4)
    number: str = field(max_length=15)


class Email(ValueObject):
    address: str = field(max_length=100)


class UniquePhone(Aggregate):
    phone: Phone | None = field(unique=True, default=None)


class UniqueEmail(Aggregate):
    email: Email = field(unique=True)


# A class split off for another set of options keeps the golden key of the
# class it split from.
GOLDEN_NAMES = {CounterWithIndex: "Counter", StringSizedKeys: "SizedKeys"}

UUID_DOMAIN = {"identity_type": "uuid"}
STRING_DOMAIN = {"identity_type": "string"}

# Each case: (name, domain config, [element], {element: model}).
CASES = [
    ("fields", UUID_DOMAIN, [Catalogue], {}),
    (
        "associations",
        UUID_DOMAIN,
        [
            Shelf,
            Book,
            Label,
        ],
        {},
    ),
    (
        "string_associations",
        STRING_DOMAIN,
        [
            Shelf,
            Book,
            Label,
        ],
        {},
    ),
    (
        "keys",
        UUID_DOMAIN,
        [
            KeyedByString,
            UnboundedUnique,
            WideUnique,
            UniqueLabels,
            PickledKey,
        ],
        {},
    ),
    ("indexes", UUID_DOMAIN, [IndexedJob], {IndexedJob: IndexedJobModel}),
    (
        "index_widths",
        UUID_DOMAIN,
        [
            SizedKeys,
            UnsizedDecimalKey,
            JsonKey,
            TextKey,
            WideKey,
            VOListKey,
            PickledVOListKey,
        ],
        {},
    ),
    (
        "string_index_widths",
        STRING_DOMAIN,
        [StringSizedKeys],
        {StringSizedKeys: StringSizedKeysModel},
    ),
    (
        "custom_model",
        UUID_DOMAIN,
        [Ticket],
        {Ticket: TicketModel},
    ),
    (
        "integer_identity_uuid_strategy",
        {"identity_type": "integer"},
        [
            Counter,
            CounterWithItems,
            CounterItem,
            IntegerKeyed,
            ModelledCounter,
        ],
        {ModelledCounter: ModelledCounterModel},
    ),
    (
        "integer_identity_function_strategy",
        {"identity_type": "integer", "identity_strategy": "function"},
        [
            CounterWithIndex,
            CounterWithItems,
            CounterItem,
            StringIdInIntegerDomain,
        ],
        {CounterWithIndex: CounterWithIndexModel},
    ),
    ("value_object_nullability", UUID_DOMAIN, [Invoice], {}),
    ("unique_value_objects", UUID_DOMAIN, [UniquePhone, UniqueEmail], {}),
    (
        "postgresql_elements",
        UUID_DOMAIN,
        [
            postgresql_elements.Person,
            postgresql_elements.Alien,
            postgresql_elements.User,
            postgresql_elements.ComplexUser,
        ],
        {},
    ),
    (
        "mssql_elements",
        UUID_DOMAIN,
        [
            mssql_elements.MssqlTestEntity,
            mssql_elements.MssqlTimestampedEntity,
        ],
        {},
    ),
    (
        "repository_elements",
        UUID_DOMAIN,
        [repository_elements.Person, repository_elements.User],
        {},
    ),
    (
        "column_mapping_elements",
        UUID_DOMAIN,
        [
            test_mysql_column_mapping.Article,
            test_mysql_column_mapping.json_holder(),
            test_choices_column_mapping.Graded,
        ],
        {},
    ),
    (
        "generic_column_elements",
        UUID_DOMAIN,
        [
            test_complex_fields.TaggedItem,
            test_complex_fields.MetadataHolder,
            test_complex_fields.Config,
            test_complex_fields.Money,
            test_complex_fields.Campaign,
            test_native_json.JsonDocument,
            test_native_array.ArrayHolder,
            test_datetime_offsets.Slot,
        ],
        {},
    ),
    (
        "generic_query_elements",
        UUID_DOMAIN,
        [
            test_filtering.Person,
            test_filtering.Contact,
            test_filtering.RetryTask,
            test_value_objects.Customer,
            test_value_objects.Subscriber,
        ],
        {},
    ),
    (
        "generic_ordering_elements",
        UUID_DOMAIN,
        [test_ordering.Person],
        {},
    ),
]


def _model_cls(model):
    """Return the model class of a ``models`` entry, which may pair it with register kwargs."""
    return model[0] if isinstance(model, tuple) else model


def build_domain(name, config, registrations, models):
    identity_function = (
        next_int if config.get("identity_strategy") == "function" else None
    )
    domain = Domain(
        name=f"DDL golden {name}",
        config={**config, "databases": {"default": {"provider": "memory"}}},
        identity_function=identity_function,
    )
    for element in registrations:
        domain.register(element)
    for model in models.values():
        domain.register(model)
    domain.init(traverse=False)
    return domain


def error_entry(exc):
    """Return a guard's refusal, recorded in place of the DDL it prevented."""
    return {"error": type(exc).__name__, "message": str(exc)}


# The MySQL table options that follow the closing parenthesis of CREATE TABLE.
_TABLE_OPTION = re.compile(r" (?=(?:CHARSET|COLLATE|COMMENT|ENGINE|ROW_FORMAT)\b)")


def sorted_table_options(create_table):
    """``create_table`` with its trailing MySQL table options in sorted order.

    SQLAlchemy 2.0 collects these options in a set, so their order follows the
    string hash and changes from one process to the next.
    """
    body, _, options = create_table.rpartition("\n)")
    if not options:
        return create_table
    return f"{body}\n){' '.join(sorted(_TABLE_OPTION.split(options)))}"


def emitted_ddl(model_cls, dialect):
    """Return the table, index and raw DDL that creating the model's table emits."""
    statements = []

    def capture(sql, *multiparams, **params):
        statements.append(str(sql.compile(dialect=dialect)).strip())

    engine = create_mock_engine(f"{dialect.name}://", capture)
    model_cls.__table__.create(engine, checkfirst=False)
    version_col = getattr(model_cls, "__mapper_args__", {}).get("version_id_col")
    return {
        "table": sorted_table_options(unquoted_collations(statements[0])),
        # Index creation follows the order of a set, so sort it.
        "indexes": sorted(statements[1:]),
        "version_id_col": None if version_col is None else version_col.name,
    }


def model_entry(provider, element, model):
    try:
        if model is None:
            model_cls = provider.model_for(element)
        else:
            model_cls = provider.model_for(element, model)
    except (ConfigurationError, IncorrectUsageError) as exc:
        return error_entry(exc)
    return emitted_ddl(model_cls, provider._engine.dialect)


def rendered_entry(element, dialect_name):
    try:
        return render_index_ddl(element, dialect_name)
    except (ConfigurationError, IncorrectUsageError) as exc:
        return error_entry(exc)


def generate_ddl(dialects):
    ddl = {}
    for case_name, config, registrations, models in CASES:
        domain = build_domain(case_name, config, registrations, models)
        try:
            with domain.domain_context():
                for dialect_name, provider_cls, uri, _ in dialects:
                    provider = provider_cls(
                        name=dialect_name,
                        domain=domain,
                        config={"provider": dialect_name, "database_uri": uri},
                    )
                    for element in registrations:
                        entry = {
                            "model": model_entry(
                                provider, element, _model_cls(models.get(element))
                            )
                        }
                        if element.meta_.indexes:
                            entry["rendered"] = rendered_entry(element, dialect_name)
                        name = GOLDEN_NAMES.get(element, element.__name__)
                        ddl[f"{dialect_name}/{case_name}/{name}"] = entry
        finally:
            domain.close()
    return ddl


def test_emitted_ddl_matches_the_golden_file():
    # A missing DBAPI module skips only its own dialect, so SQLite keeps
    # running wherever the server drivers are not installed.
    dialects = [
        d
        for d in DIALECTS
        if any(importlib.util.find_spec(module) is not None for module in d[3])
    ]
    assert dialects, "no dialect has its DBAPI module installed"

    ddl = generate_ddl(dialects)
    assert ddl, "no DDL was generated"

    if REGENERATE:
        assert len(dialects) == len(DIALECTS), "regenerate with every DBAPI module"
        GOLDEN_FILE.write_text(json.dumps(ddl, indent=2, sort_keys=True) + "\n")

    ran = {name for name, *_ in dialects}
    golden = {
        key: value
        for key, value in json.loads(GOLDEN_FILE.read_text()).items()
        if key.split("/", 1)[0] in ran
    }
    assert sorted(ddl) == sorted(golden)
    for key in sorted(golden):
        assert ddl[key] == golden[key], key
