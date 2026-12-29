"""An added ``id`` and a field that holds it share one column type, so a SQL join matches.

#2340
"""

import itertools
import uuid

import pytest
from sqlalchemy import inspect, text

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field
from tests.shared import provider_adapter

pytestmark = [pytest.mark.sqlite, pytest.mark.no_test_domain]

_counter = itertools.count(1)


def next_int() -> int:
    return next(_counter)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)


class UUIDOrder(Aggregate):
    customer_id: uuid.UUID


class IntOrder(Aggregate):
    customer_id: int


@pytest.fixture
def make_domain():
    domains = []

    def build(identity_type: str, order_cls: type) -> Domain:
        config: dict = {
            "databases": {
                "default": {"provider": "sqlite", "database_uri": "sqlite:///:memory:"}
            },
            "identity_type": identity_type,
        }
        identity_function = None
        if identity_type == "integer":
            # The default ``uuid`` strategy makes integers no SQL column holds.
            config["identity_strategy"] = "function"
            identity_function = next_int
        domain = Domain(name="Join", config=config, identity_function=identity_function)
        domains.append(domain)
        domain.register(Customer)
        domain.register(order_cls)
        domain.init(traverse=False)
        return domain

    yield build

    for domain in domains:
        domain.close()


def _column_types(domain: Domain) -> dict[str, dict[str, str]]:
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


def _joined_order_ids(domain: Domain, order_table: str) -> list:
    provider = provider_adapter(domain, "default")
    with provider._engine.connect() as conn:
        rows = conn.execute(
            text(
                f"SELECT o.id FROM {order_table} o "
                "JOIN customer c ON o.customer_id = c.id"
            )
        )
        return [row[0] for row in rows]


def test_a_uuid_identity_joins_a_uuid_field(make_domain):
    domain = make_domain("uuid", UUIDOrder)
    with domain.domain_context():
        columns = _column_types(domain)
        customer = Customer(name="Ann")
        order = UUIDOrder(customer_id=customer.id)
        domain.repository_for(Customer).add(customer)
        domain.repository_for(UUIDOrder).add(order)

        joined = _joined_order_ids(domain, "uuid_order")

    assert columns["customer"]["id"] == columns["uuid_order"]["customer_id"]
    assert columns["customer"]["id"] == "CHAR(32)"
    assert order.customer_id == customer.id
    assert joined == [order.id.hex]


def test_an_integer_identity_joins_an_int_field(make_domain):
    domain = make_domain("integer", IntOrder)
    with domain.domain_context():
        columns = _column_types(domain)
        customer = Customer(name="Ann")
        order = IntOrder(customer_id=customer.id)
        domain.repository_for(Customer).add(customer)
        domain.repository_for(IntOrder).add(order)

        joined = _joined_order_ids(domain, "int_order")

    assert columns["customer"]["id"] == "INTEGER"
    assert columns["int_order"]["customer_id"] == "INTEGER"
    assert order.customer_id == customer.id
    assert joined == [order.id]
