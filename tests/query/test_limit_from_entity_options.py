from protean import Aggregate, Entity
from protean.fields import Date, Float, HasMany, Integer, String


class Order(Aggregate):
    ordered_on: Date()
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_id: String(max_length=50)
    quantity: Integer()
    price: Float()


class OrderItemWithExplicitLimit(Entity, part_of=Order, limit=500):
    product_id: String(max_length=50)


class UnlimitedOrderItem(Entity, part_of=Order, limit=None):
    product_id: String(max_length=50)


class OrderItemWithNegativeLimit(Entity, part_of=Order, limit=-1):
    product_id: String(max_length=50)


def test_entity_query_limit_is_100_by_default(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItem)

    assert test_domain.repository_for(OrderItem).query._limit == 100


def test_entity_query_limit_can_be_explicitly_set_in_entity_config(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItemWithExplicitLimit)

    assert test_domain.repository_for(OrderItemWithExplicitLimit).query._limit == 500


def test_entity_query_limit_is_unlimited_when_limit_is_set_to_none(test_domain):
    test_domain.register(Order)
    test_domain.register(UnlimitedOrderItem)

    assert test_domain.repository_for(UnlimitedOrderItem).query._limit is None


def test_entity_query_limit_is_unlimited_when_limit_is_set_to_negative_value(
    test_domain,
):
    test_domain.register(Order)
    test_domain.register(OrderItemWithNegativeLimit)

    assert test_domain.repository_for(OrderItemWithNegativeLimit).query._limit is None
