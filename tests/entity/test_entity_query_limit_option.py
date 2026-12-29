import datetime

from protean import Aggregate, Entity
from protean.fields import field


class Order(Aggregate):
    ordered_on: datetime.date | None = None
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderItemWithLimit(Entity, part_of=Order, limit=5000):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderItemWithoutLimit(Entity, part_of=Order, limit=None):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderItemWithNegativeLimit(Entity, part_of=Order, limit=-1):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


def test_entity_query_limit_is_1000_by_default(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItem)

    assert Order.meta_.limit == 100
    assert OrderItem.meta_.limit == 100


def test_entity_query_limit_can_be_explicitly_set_in_entity_config(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItemWithLimit)

    assert Order.meta_.limit == 100
    assert OrderItemWithLimit.meta_.limit == 5000


def test_entity_query_limit_can_be_unlimited(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItemWithoutLimit)

    assert Order.meta_.limit == 100
    assert OrderItemWithoutLimit.meta_.limit is None


def test_entity_query_limit_is_unlimited_when_limit_is_set_to_negative_value(
    test_domain,
):
    test_domain.register(Order)
    test_domain.register(OrderItemWithNegativeLimit)

    assert Order.meta_.limit == 100
    assert OrderItemWithNegativeLimit.meta_.limit is None
