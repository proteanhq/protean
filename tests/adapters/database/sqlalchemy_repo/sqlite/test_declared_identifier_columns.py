"""A declared identifier and each column that links to it take the identifier's type.

This holds on every ``identity_type``. The implicit ``id``, and an ``Auto`` or ``Identifier`` field that sets no
``identity_type`` and is not ``Auto(increment=True)``, keep the column the
domain's ``identity_type`` sets.
"""

import itertools
import uuid
from decimal import Decimal
from typing import Annotated

import pytest
from pydantic import Field
from sqlalchemy import inspect

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import (
    Auto,
    Float,
    HasMany,
    Identifier,
    Integer,
    Reference,
    String,
)
from protean.fields.association import _ReferenceField
from protean.utils.reflection import attributes
from tests.shared import provider_adapter

IDENTITY_TYPES = ["string", "integer", "uuid"]
DOMAIN_COLUMNS = {"string": "VARCHAR(255)", "integer": "INTEGER", "uuid": "CHAR(32)"}

_counter = itertools.count(1)


def next_int() -> int:
    return next(_counter)


def sqlite_domain(identity_type: str) -> Domain:
    config: dict = {
        "databases": {
            "default": {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
        },
        "identity_type": identity_type,
    }
    if identity_type == "integer":
        # The default ``uuid`` strategy makes integers no SQL column holds.
        config["identity_strategy"] = "function"
        return Domain(
            name="DeclaredIdentifiers", config=config, identity_function=next_int
        )
    return Domain(name="DeclaredIdentifiers", config=config)


def create_tables(domain: Domain) -> dict[str, dict[str, str]]:
    """Create every registered table and return its column types by table name."""
    provider = provider_adapter(domain, "default")
    provider.create_schema()
    inspector = inspect(provider._engine)
    dialect = provider._engine.dialect
    return {
        table: {
            column["name"]: column["type"].compile(dialect=dialect)
            for column in inspector.get_columns(table)
        }
        for table in inspector.get_table_names()
    }


def base_type(column_type: str) -> str:
    return column_type.split("(")[0]


def round_trip(domain: Domain, aggregate, identity):
    """Save ``aggregate`` and load it back by ``identity``, or by its own id when ``None``."""
    repo = domain.repository_for(type(aggregate))
    repo.add(aggregate)
    if identity is None:
        identity = aggregate.id
    return repo.get(identity)


def _element(domain: Domain, name: str):
    for elements in (domain.registry.aggregates, domain.registry.entities):
        for fqn, record in elements.items():
            if fqn.endswith(f".{name}"):
                return record.cls
    raise LookupError(name)


@pytest.mark.sqlite
@pytest.mark.parametrize("identity_type", IDENTITY_TYPES)
class TestADeclaredIdentifierGetsItsOwnColumnType:
    @pytest.fixture
    def domain(self, identity_type):
        domain = sqlite_domain(identity_type)

        class Book(Aggregate):
            isbn: String(identifier=True)
            title: String(max_length=50)

        domain.register(Book)

        class Invoice(Aggregate):
            number: Integer(identifier=True)
            customer: String(max_length=50)

        domain.register(Invoice)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain

    def test_a_string_identifier_gets_a_varchar_column(self, domain):
        columns = create_tables(domain)

        assert columns["book"]["isbn"] == "VARCHAR(255)"

    def test_an_integer_identifier_gets_an_integer_column(self, domain):
        columns = create_tables(domain)

        assert columns["invoice"]["number"] == "INTEGER"

    def test_a_string_identifier_saves_and_loads_back(self, domain):
        create_tables(domain)
        Book = _element(domain, "Book")

        loaded = round_trip(domain, Book(isbn="978-1", title="T"), "978-1")

        assert loaded.isbn == "978-1"
        assert type(loaded.isbn) is str

    def test_an_integer_identifier_saves_and_loads_back(self, domain):
        create_tables(domain)
        Invoice = _element(domain, "Invoice")

        loaded = round_trip(domain, Invoice(number=7, customer="Ann"), 7)

        assert loaded.number == 7
        assert type(loaded.number) is int


@pytest.mark.sqlite
@pytest.mark.parametrize("identity_type", IDENTITY_TYPES)
class TestALinkColumnTakesTheParentIdentifierType:
    @pytest.fixture
    def domain(self, identity_type):
        domain = sqlite_domain(identity_type)

        class StringParent(Aggregate):
            code: String(identifier=True)
            children: HasMany("StringChild")

        domain.register(StringParent)

        class StringChild(Entity, part_of=StringParent):
            name: String(max_length=50)

        domain.register(StringChild)

        class IntegerParent(Aggregate):
            number: Integer(identifier=True)
            children: HasMany("IntegerChild")

        domain.register(IntegerParent)

        class IntegerChild(Entity, part_of=IntegerParent):
            name: String(max_length=50)

        domain.register(IntegerChild)

        class ImplicitParent(Aggregate):
            children: HasMany("ImplicitChild")

        domain.register(ImplicitParent)

        class ImplicitChild(Entity, part_of=ImplicitParent):
            name: String(max_length=50)

        domain.register(ImplicitChild)

        class Loan(Aggregate):
            invoice: Reference("IntegerParent")

        domain.register(Loan)

        class Lease(Aggregate):
            book: Reference("StringParent")

        domain.register(Lease)

        class Counter(Aggregate):
            seq: Auto(identifier=True, increment=True)

        domain.register(Counter)

        class Tally(Aggregate):
            counter: Reference("Counter")

        domain.register(Tally)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain

    @pytest.mark.parametrize(
        "parent_table, parent_column, child_table, link_column",
        [
            ("string_parent", "code", "string_child", "string_parent_code"),
            ("integer_parent", "number", "integer_child", "integer_parent_number"),
            ("implicit_parent", "id", "implicit_child", "implicit_parent_id"),
            ("integer_parent", "number", "loan", "invoice_number"),
            ("string_parent", "code", "lease", "book_code"),
            ("counter", "seq", "tally", "counter_seq"),
        ],
    )
    def test_the_link_column_has_the_parent_identifier_type(
        self, domain, parent_table, parent_column, child_table, link_column
    ):
        columns = create_tables(domain)

        # Outside MySQL a string link column carries no length.
        assert base_type(columns[child_table][link_column]) == base_type(
            columns[parent_table][parent_column]
        )

    @pytest.mark.parametrize(
        "child_table, link_column, column_type",
        [
            ("string_child", "string_parent_code", "VARCHAR"),
            ("integer_child", "integer_parent_number", "INTEGER"),
            ("loan", "invoice_number", "INTEGER"),
            ("lease", "book_code", "VARCHAR"),
            ("tally", "counter_seq", "INTEGER"),
        ],
    )
    def test_a_link_to_a_declared_identifier_has_its_type(
        self, domain, child_table, link_column, column_type
    ):
        columns = create_tables(domain)

        assert base_type(columns[child_table][link_column]) == column_type

    def test_the_implicit_parent_link_column_follows_the_domain(
        self, domain, identity_type
    ):
        columns = create_tables(domain)

        assert base_type(columns["implicit_child"]["implicit_parent_id"]) == (
            base_type(DOMAIN_COLUMNS[identity_type])
        )

    def test_every_link_resolves_its_target_after_init(self, domain):
        links = [
            field_obj
            for name in (
                "StringChild",
                "IntegerChild",
                "ImplicitChild",
                "Loan",
                "Lease",
                "Tally",
            )
            for field_obj in attributes(_element(domain, name)).values()
            if type(field_obj) is _ReferenceField
        ]

        assert len(links) == 6
        assert all(isinstance(link.reference.to_cls, type) for link in links)

    def test_child_links_save_and_load_back(self, domain):
        create_tables(domain)
        StringParent = _element(domain, "StringParent")
        StringChild = _element(domain, "StringChild")
        IntegerParent = _element(domain, "IntegerParent")
        IntegerChild = _element(domain, "IntegerChild")

        string_repo = domain.repository_for(StringParent)
        string_repo.add(StringParent(code="P-1", children=[StringChild(name="a")]))
        integer_repo = domain.repository_for(IntegerParent)
        integer_repo.add(IntegerParent(number=7, children=[IntegerChild(name="b")]))

        string_loaded = string_repo.get("P-1")
        integer_loaded = integer_repo.get(7)

        assert [c.name for c in string_loaded.children] == ["a"]
        assert string_loaded.children[0].string_parent_code == "P-1"
        assert [c.name for c in integer_loaded.children] == ["b"]
        assert integer_loaded.children[0].integer_parent_number == 7

    def test_a_reference_holder_loads_the_link_value_from_its_column(self, domain):
        # A ``HasMany`` child takes its link value from the parent object, so
        # only an aggregate that holds a ``Reference`` reads the link column.
        create_tables(domain)
        Loan = _element(domain, "Loan")
        Lease = _element(domain, "Lease")
        Tally = _element(domain, "Tally")

        loan = round_trip(domain, Loan(invoice_number=7), None)
        lease = round_trip(domain, Lease(book_code="P-1"), None)
        tally = round_trip(domain, Tally(counter_seq=3), None)

        assert loan.invoice_number == 7
        assert type(loan.invoice_number) is int
        assert lease.book_code == "P-1"
        assert type(lease.book_code) is str
        assert tally.counter_seq == 3
        assert type(tally.counter_seq) is int


@pytest.mark.sqlite
@pytest.mark.parametrize("identity_type", IDENTITY_TYPES)
class TestAnIdentifierWithNoTypeFollowsTheDomain:
    @pytest.fixture
    def domain(self, identity_type):
        domain = sqlite_domain(identity_type)

        class Implicit(Aggregate):
            title: String(max_length=50)

        domain.register(Implicit)

        class WithAuto(Aggregate):
            ref: Auto(identifier=True)

        domain.register(WithAuto)

        class WithIdentifier(Aggregate):
            ref: Identifier(identifier=True)

        domain.register(WithIdentifier)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain

    @pytest.mark.parametrize(
        "table, column",
        [("implicit", "id"), ("with_auto", "ref"), ("with_identifier", "ref")],
    )
    def test_the_column_follows_the_domain_identity_type(
        self, domain, identity_type, table, column
    ):
        columns = create_tables(domain)

        assert columns[table][column] == DOMAIN_COLUMNS[identity_type]


@pytest.mark.sqlite
@pytest.mark.parametrize("identity_type", IDENTITY_TYPES)
class TestAnIdentifierOfAnotherTypeGetsItsOwnColumn:
    @pytest.fixture
    def domain(self, identity_type):
        domain = sqlite_domain(identity_type)

        class Device(Aggregate):
            serial: Annotated[uuid.UUID, Field(json_schema_extra={"identifier": True})]

        domain.register(Device)

        class Mixed(Aggregate):
            key: Annotated[int | str, Field(json_schema_extra={"identifier": True})]

        domain.register(Mixed)

        class Priced(Aggregate):
            price: Annotated[Decimal, Field(json_schema_extra={"identifier": True})]

        domain.register(Priced)

        class Weighed(Aggregate):
            weight: Float(identifier=True)

        domain.register(Weighed)

        domain.init(traverse=False)
        with domain.domain_context():
            yield domain

    @pytest.mark.parametrize(
        "table, column, column_type",
        [
            ("device", "serial", "CHAR(32)"),
            ("mixed", "key", "VARCHAR(255)"),
            ("priced", "price", "NUMERIC"),
            ("weighed", "weight", "FLOAT"),
        ],
    )
    def test_the_column_type(self, domain, table, column, column_type):
        columns = create_tables(domain)

        assert columns[table][column] == column_type

    def test_a_uuid_identifier_saves_and_loads_back(self, domain):
        create_tables(domain)
        Device = _element(domain, "Device")
        serial = uuid.uuid4()

        loaded = round_trip(domain, Device(serial=serial), serial)

        assert loaded.serial == serial
        assert type(loaded.serial) is uuid.UUID

    def test_a_union_identifier_stores_a_string_value(self, domain):
        create_tables(domain)
        Mixed = _element(domain, "Mixed")

        loaded = round_trip(domain, Mixed(key="abc"), "abc")

        assert loaded.key == "abc"
