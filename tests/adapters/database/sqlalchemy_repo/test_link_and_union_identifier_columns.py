"""A link column takes the length, precision and timezone handling of the
identifier it points to, and an identifier of several types stays a string
column on every dialect."""

import decimal
from datetime import datetime
from typing import Annotated

import pytest
from pydantic import Field
from sqlalchemy.dialects import mssql, mysql, postgresql

from protean.adapters.database.sqlalchemy import UTCDateTime, _build_column
from protean.core.aggregate import BaseAggregate
from protean.domain import Domain
from protean.fields import DateTime, Decimal, Reference
from protean.utils.reflection import attributes, fields
from tests.shared import provider_adapter

pytestmark = pytest.mark.no_test_domain

DIALECTS = {
    "postgresql": postgresql.dialect(),
    "mysql": mysql.dialect(),
    "mssql": mssql.dialect(),
}
# A test id that names a service would skip the test without that service.
DIALECT_NAMES = [pytest.param(name, id=f"{name}-ddl") for name in DIALECTS]


@pytest.fixture
def domain():
    domain = Domain(name="LinkColumns")

    @domain.aggregate
    class Priced(BaseAggregate):
        price: Decimal(identifier=True, precision=12, scale=2)

    @domain.aggregate
    class Stamped(BaseAggregate):
        at: DateTime(identifier=True)

    @domain.aggregate
    class Holder(BaseAggregate):
        priced: Reference("Priced")
        stamped: Reference("Stamped")

    @domain.aggregate
    class Mixed(BaseAggregate):
        key: Annotated[list[int] | str, Field(json_schema_extra={"identifier": True})]

    domain.init(traverse=False)
    with domain.domain_context():
        yield domain


def _compiled(field_obj, name, owner, dialect_name):
    column = _build_column(field_obj, name, owner, dialect_name, required=False)
    return column, column.type.compile(dialect=DIALECTS[dialect_name])


def _aggregate(domain, name):
    return next(
        record.cls
        for fqn, record in domain.registry.aggregates.items()
        if fqn.endswith(f".{name}")
    )


@pytest.mark.parametrize("dialect_name", DIALECT_NAMES)
def test_a_link_to_a_decimal_identifier_keeps_its_precision_and_scale(
    domain, dialect_name
):
    Holder = _aggregate(domain, "Holder")
    link = attributes(Holder)["priced_price"]

    column, compiled = _compiled(link, "priced_price", Holder, dialect_name)

    assert compiled.replace(" ", "") in ("NUMERIC(12,2)", "DECIMAL(12,2)")
    assert not column.primary_key
    assert not column.unique


@pytest.mark.parametrize(
    "dialect_name, column_type",
    [
        pytest.param("mysql", "DATETIME(6)", id="mysql-ddl"),
        pytest.param("mssql", "DATETIME2", id="mssql-ddl"),
    ],
)
def test_a_link_to_a_datetime_identifier_keeps_its_precision_and_utc_storage(
    domain, dialect_name, column_type
):
    Holder = _aggregate(domain, "Holder")
    Stamped = _aggregate(domain, "Stamped")
    link = attributes(Holder)["stamped_at"]

    link_column, link_type = _compiled(link, "stamped_at", Holder, dialect_name)
    _, target_type = _compiled(fields(Stamped)["at"], "at", Stamped, dialect_name)

    assert isinstance(link_column.type, UTCDateTime)
    assert link_type == target_type == column_type


@pytest.mark.parametrize("dialect_name", DIALECT_NAMES)
def test_a_union_identifier_led_by_a_list_gets_a_string_column(domain, dialect_name):
    Mixed = _aggregate(domain, "Mixed")

    column, compiled = _compiled(fields(Mixed)["key"], "key", Mixed, dialect_name)

    assert column.primary_key
    assert compiled == "VARCHAR(255)"


@pytest.mark.sqlite
def test_links_to_decimal_and_datetime_identifiers_save_and_load_back():
    domain = Domain(
        name="LinkRoundTrip",
        config={
            "databases": {
                "default": {
                    "provider": "sqlite",
                    "database_uri": "sqlite:///:memory:",
                }
            }
        },
    )

    @domain.aggregate
    class Priced(BaseAggregate):
        price: Decimal(identifier=True, precision=12, scale=2)

    @domain.aggregate
    class Stamped(BaseAggregate):
        at: DateTime(identifier=True)

    @domain.aggregate
    class Holder(BaseAggregate):
        priced: Reference("Priced")
        stamped: Reference("Stamped")

    domain.init(traverse=False)
    with domain.domain_context():
        provider_adapter(domain, "default").create_schema()
        at = datetime(2026, 1, 2, 3, 4, 5, 123456)
        price = decimal.Decimal("10.25")
        domain.repository_for(Priced).add(Priced(price=price))
        domain.repository_for(Stamped).add(Stamped(at=at))
        holder = Holder(priced_price=price, stamped_at=at)
        domain.repository_for(Holder).add(holder)

        loaded = domain.repository_for(Holder).get(holder.id)

        assert loaded.priced_price == price
        assert loaded.stamped_at.replace(tzinfo=None) == at
        assert domain.repository_for(Priced).get(loaded.priced_price).price == price
