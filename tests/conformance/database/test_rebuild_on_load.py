"""Stored values that a repository load keeps, and stored values that it refuses."""

import datetime
import types
from datetime import UTC

import pytest
import sqlalchemy as sa

from protean import (
    Aggregate,
    DatabaseModel,
    Entity,
    Projection,
    ValueObject,
    invariant,
)
from protean.core.value_object import value_object_from_entity
from protean.exceptions import ValidationError
from protean.fields import HasMany, Identifier, Reference, field, timestamp
from protean.fields import ValueObject as ValueObjectField
from protean.port.database import DatabaseCapabilities
from tests.shared import FrozenClock, provider_adapter

pytestmark = pytest.mark.requires(DatabaseCapabilities.CRUD)

T1 = datetime.datetime(2026, 3, 1, 9, 30, tzinfo=UTC)
T2 = datetime.datetime(2026, 3, 2, 9, 30, tzinfo=UTC)
LATER = datetime.datetime(2026, 6, 1, tzinfo=UTC)


class Address(ValueObject):
    street: str = field(max_length=50)
    city: str = field(max_length=50)
    source: str = field(default="typed", max_length=20, init=False)


class Item(Entity):
    sku: str = field(max_length=20)
    checked: bool = field(default=False, init=False)

    def check(self) -> None:
        self.checked = True


class Order(Aggregate):
    name: str = field(max_length=10)
    code: str = field(default="C-1", max_length=10, frozen=True)
    amount: int = 1
    status: str = field(default="DRAFT", max_length=10, init=False)
    address = ValueObjectField(Address)
    items = HasMany(Item)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")

    def place(self) -> None:
        self.status = "PLACED"

    @invariant.post
    def amount_stays_under_the_limit(self) -> None:
        if self.amount > 100:
            raise ValidationError({"amount": ["is over the limit"]})


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    total: int = 0
    rank: int = field(default=1, init=False)
    address = ValueObjectField(Address)
    built_at: datetime.datetime = timestamp(on="create")


class Customer(Aggregate):
    name: str = field(max_length=20)
    joined_at: datetime.datetime = timestamp(on="create")


CustomerLabel = value_object_from_entity(
    Customer, name="CustomerLabel", exclude={"joined_at"}
)


class Booking(Aggregate):
    """A class with a ``from_dict`` of its own, as 0.18 allowed."""

    seats: int = 1
    customer = Reference(Customer, referenced_as="_customer_ref")
    label = ValueObjectField(CustomerLabel)

    @classmethod
    def from_dict(cls, data):
        raise AssertionError("a load calls no from_dict of the class")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    database_type = provider_adapter(test_domain).__class__.database_type
    is_sql = database_type not in ("memory", "elasticsearch")
    # The ``Text`` column lets a row hold a longer name than the field accepts.
    renames = {"name": sa.Column("full_name", sa.Text) if is_sql else "full_name"}
    model = types.new_class(
        "OrderModel",
        (DatabaseModel,),
        {
            "part_of": Order,
            "database_type": database_type,
            "schema_name": "rebuilt_order",
        },
        lambda namespace: namespace.update(renames),
    )
    test_domain.register(Address)
    test_domain.register(Order)
    test_domain.register(Item, part_of=Order)
    test_domain.register(OrderSummary)
    test_domain.register(Customer)
    test_domain.register(CustomerLabel)
    test_domain.register(Booking)
    test_domain.register(model)
    test_domain.init(traverse=False)
    test_domain.clock = FrozenClock(T1)


@pytest.fixture
def repository(test_domain, db):
    return test_domain.repository_for(Order)


def _write(domain, identifier, **values):
    """Write ``values``, keyed by stored name, over a stored order without the repository."""
    dao = domain.repository_for(Order)._dao
    provider = provider_adapter(domain)
    match provider.__class__.database_type:
        case "memory":
            session = provider.new_session()
            row = session._db["data"][dao.schema_name][identifier]
            session.write(dao.schema_name, identifier, {**row, **values})
            provider.commit(session)
        case "elasticsearch":
            index = dao.database_model_cls._index._name
            client = provider.get_connection()
            client.update(index=index, id=identifier, doc=values, refresh=True)
        case _:
            table = dao.database_model_cls.__table__
            with provider._engine.begin() as connection:
                result = connection.execute(
                    sa.update(table).where(table.c.id == identifier).values(**values)
                )
            assert result.rowcount == 1


def _add_order(repository):
    item = Item(sku="A-1")
    item.check()
    order = Order(
        id="ord-1",
        name="Ann",
        code="C-9",
        address=Address.from_dict(
            {"street": "1 Main St", "city": "Pune", "source": "imported"}, rebuild=True
        ),
        items=[item],
    )
    order.place()
    repository.add(order)
    return order


def test_an_aggregate_loads_with_every_saved_value(test_domain, repository):
    order = _add_order(repository)
    test_domain.clock = FrozenClock(LATER)

    loaded = repository.get("ord-1")

    assert loaded.to_dict() == order.to_dict()
    assert loaded.name == "Ann"
    assert loaded.status == "PLACED"
    assert loaded.address == order.address
    assert loaded.address.source == "imported"
    assert [(item.id, item.checked) for item in loaded.items] == [
        (order.items[0].id, True)
    ]


def test_a_projection_loads_with_every_saved_value(test_domain, db):
    repository = test_domain.repository_for(OrderSummary)
    summary = OrderSummary(
        order_id="ord-1", total=40, address=Address(street="1 Main St", city="Pune")
    )
    summary.rank = 7
    repository.add(summary)
    test_domain.clock = FrozenClock(LATER)

    loaded = repository.get("ord-1")

    assert loaded.to_dict() == summary.to_dict()
    assert loaded.rank == 7
    assert loaded.built_at == T1


def test_stored_times_a_frozen_value_and_the_version_load_as_stored(
    test_domain, repository
):
    _add_order(repository)
    for clock_time, name in ((T1, "Bob"), (T1, "Cid"), (T2, "Dee")):
        test_domain.clock = FrozenClock(clock_time)
        order = repository.get("ord-1")
        order.name = name
        repository.add(order)
    test_domain.clock = FrozenClock(LATER)

    loaded = repository.get("ord-1")

    assert loaded._version == 3
    assert (loaded.placed_at, loaded.updated_at) == (T1, T2)
    assert loaded.code == "C-9"


def test_a_stored_value_over_its_max_length_raises(test_domain, repository):
    _add_order(repository)
    _write(test_domain, "ord-1", full_name="n" * 11)

    with pytest.raises(ValidationError) as exc:
        repository.get("ord-1")

    assert exc.value.messages == {"name": ["String should have at most 10 characters"]}


def test_a_stored_value_that_breaks_a_post_invariant_raises(test_domain, repository):
    _add_order(repository)
    _write(test_domain, "ord-1", amount=101)

    with pytest.raises(ValidationError) as exc:
        repository.get("ord-1")

    assert exc.value.messages == {"amount": ["is over the limit"]}


def test_a_valid_value_written_straight_into_storage_loads(test_domain, repository):
    _add_order(repository)
    _write(test_domain, "ord-1", full_name="Zed", amount=100)

    loaded = repository.get("ord-1")

    assert (loaded.name, loaded.amount) == ("Zed", 100)


def test_an_underscore_link_and_a_copied_value_object_load_as_saved(test_domain, db):
    repository = test_domain.repository_for(Booking)
    # The value object leaves out the time field of its source class.
    label = CustomerLabel(id="c-1", name="Ann")
    repository.add(Booking(id="b-1", seats=2, _customer_ref="c-1", label=label))

    loaded = repository.get("b-1")

    assert loaded.seats == 2
    assert loaded._customer_ref == "c-1"
    assert loaded.label == label
