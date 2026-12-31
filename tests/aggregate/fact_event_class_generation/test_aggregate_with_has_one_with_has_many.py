import datetime
from typing import get_origin

import pytest

from protean import Aggregate, Entity, Event
from protean.core.aggregate import element_to_fact_event
from protean.fields import field
from protean.fields.embedded import embedded_value_object_cls
from protean.utils.reflection import declared_fields


class Shipment(Aggregate):
    tracking_id: str | None = field(max_length=50, default=None)
    order: "Order | None" = None


class Order(Entity, part_of=Shipment):
    ordered_on: datetime.date | None = None
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Shipment)
    test_domain.register(Order)
    test_domain.register(OrderItem)
    test_domain.init(traverse=False)


@pytest.fixture
def event_cls():
    return element_to_fact_event(Shipment)


def test_fact_event_class_generation(event_cls):
    assert event_cls.__name__ == "ShipmentFactEvent"
    assert issubclass(event_cls, Event)
    assert len(declared_fields(event_cls)) == 3

    assert all(
        field_name in declared_fields(event_cls)
        for field_name in ["tracking_id", "order", "id"]
    )


def test_order_is_a_value_object(event_cls):
    order_field = declared_fields(event_cls)["order"]

    assert embedded_value_object_cls(order_field).__name__ == "OrderValueObject"


def test_order_items_is_a_list_of_value_objects(event_cls):
    order_field = declared_fields(event_cls)["order"]
    order_items_field = declared_fields(embedded_value_object_cls(order_field))["items"]

    assert get_origin(order_items_field._python_type) is list
    assert order_items_field.content_type.__name__ == "OrderItemValueObject"


def test_order_value_object_fields(event_cls):
    order_field = declared_fields(event_cls)["order"]
    order_cls = embedded_value_object_cls(order_field)

    assert len(declared_fields(order_cls)) == 3
    assert all(
        field_name in declared_fields(order_cls)
        for field_name in ["ordered_on", "items", "id"]
    )


def test_order_items_value_object_fields(event_cls):
    order_field = declared_fields(event_cls)["order"]
    order_items_field = declared_fields(embedded_value_object_cls(order_field))["items"]
    order_items_vo_cls = order_items_field.content_type

    assert len(declared_fields(order_items_vo_cls)) == 4
    assert all(
        field_name in declared_fields(order_items_vo_cls)
        for field_name in ["product_id", "quantity", "price", "id"]
    )
