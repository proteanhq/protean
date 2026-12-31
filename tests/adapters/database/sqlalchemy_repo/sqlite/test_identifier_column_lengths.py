"""A string identifier column takes the identifier's ``max_length``, else 36 for generated UUID text, else 255."""

import pytest
from sqlalchemy import inspect

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import FieldSpec, auto, field
from tests.shared import provider_adapter

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]


def forty_characters() -> str:
    return "F" * 40


class Coupon(Aggregate):
    code: str = field(identifier=True, max_length=20)
    campaign: str = field(unique=True, max_length=30)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Ticket(Aggregate):
    ticket_id: str = auto(identifier=True)


class Account(Aggregate):
    ref: str = auto(identifier=True)


class Book(Aggregate):
    isbn: str = field(identifier=True, max_length=13)


class Shelf(Aggregate):
    label = FieldSpec(str, identifier=True)


class Note(Aggregate):
    slug = FieldSpec(str, field_kind="text", identifier=True)


class Product(Aggregate):
    sku: str = field(identifier=True, max_length=13)
    variants: list["Variant"] = field(via="product_sku", default_factory=list)


class Variant(Entity, part_of=Product):
    colour: str | None = field(max_length=20, default=None)


class Voucher(Aggregate):
    voucher_id: str = auto(identifier=True, max_length=255)


class Badge(Aggregate):
    badge_id: str = field(
        identifier=True, max_length=255, default_factory=forty_characters
    )


def sqlite_domain(*elements, **config) -> Domain:
    domain = Domain(
        name="IdentifierLengths",
        config={
            "databases": {
                "default": {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
            },
            "identity_type": "string",
            **config,
        },
    )
    if config.get("identity_strategy") == "function":
        domain._identity_function = lambda: "FN-1"
    for element in elements:
        domain.register(element)
    domain.init(traverse=False)
    return domain


def column_types(domain: Domain) -> dict[str, dict[str, str]]:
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


@pytest.fixture
def uuid_strategy_columns():
    domain = sqlite_domain(
        Coupon, Customer, Ticket, Account, Book, Shelf, Note, Product, Variant
    )
    try:
        with domain.domain_context():
            yield column_types(domain)
    finally:
        domain.close()


@pytest.mark.parametrize(
    "table, column, expected",
    [
        ("coupon", "code", "VARCHAR(20)"),
        ("coupon", "campaign", "VARCHAR(30)"),
        ("customer", "id", "VARCHAR(36)"),
        ("ticket", "ticket_id", "VARCHAR(36)"),
        ("account", "ref", "VARCHAR(36)"),
        ("book", "isbn", "VARCHAR(13)"),
        ("shelf", "label", "VARCHAR(255)"),
        ("note", "slug", "VARCHAR(255)"),
        ("product", "sku", "VARCHAR(13)"),
    ],
)
def test_the_column_length_on_the_uuid_strategy(
    uuid_strategy_columns, table, column, expected
):
    assert uuid_strategy_columns[table][column] == expected


def test_an_identifier_field_on_the_function_strategy_is_varchar_255():
    domain = sqlite_domain(Voucher, identity_strategy="function")
    try:
        with domain.domain_context():
            columns = column_types(domain)
    finally:
        domain.close()

    assert columns["voucher"]["voucher_id"] == "VARCHAR(255)"


def test_an_identifier_with_its_own_function_stores_a_40_character_value():
    domain = sqlite_domain(Badge)
    try:
        with domain.domain_context():
            columns = column_types(domain)
            badge = Badge()
            domain.repository_for(Badge).add(badge)
            loaded = domain.repository_for(Badge).get(badge.badge_id)
    finally:
        domain.close()

    assert columns["badge"]["badge_id"] == "VARCHAR(255)"
    assert loaded.badge_id == "F" * 40
