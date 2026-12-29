import datetime

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import element_to_fact_event
from protean.fields import ValueObject, field
from protean.fields.basic import ValueObjectList
from protean.utils.reflection import declared_fields


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    orders: list["Order"] = field(default_factory=list)


class Order(Entity, part_of=Customer):
    ordered_on: datetime.date | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Customer)
    test_domain.register(Order)
    test_domain.init(traverse=False)


@pytest.fixture
def event_cls():
    return element_to_fact_event(Customer)


def test_fact_event_class_generation(event_cls):
    assert event_cls.__name__ == "CustomerFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 3

    assert all(
        field_name in declared_fields(event_cls)
        for field_name in ["name", "orders", "id"]
    )


def test_orders_is_a_list_of_value_objects(event_cls):
    orders_field = declared_fields(event_cls)["orders"]

    assert isinstance(orders_field, ValueObjectList)
    assert isinstance(orders_field.content_type, ValueObject)
    assert orders_field.content_type._value_object_cls.__name__ == "OrderValueObject"


def test_order_value_object_fields(event_cls):
    orders_field = declared_fields(event_cls)["orders"]
    order_vo_cls = orders_field.content_type._value_object_cls

    assert len(declared_fields(order_vo_cls)) == 2
    assert all(
        field_name in declared_fields(order_vo_cls)
        for field_name in ["ordered_on", "id"]
    )
