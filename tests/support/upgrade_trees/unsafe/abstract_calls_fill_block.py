from protean import Aggregate
from protean.core.entity import BaseEntity


class Order(Aggregate):
    pass


class Payment(Aggregate):
    pass


class Item(BaseEntity, part_of=Order):
    pass


def test_orders(test_domain):
    test_domain.register(Order, abstract=True)
    test_domain.register(Payment, abstract=True)
