from fa_shop.money import Money
from protean.core.aggregate import BaseAggregate
from protean.fields import String, ValueObject


class Order(BaseAggregate):
    name = String()
    price = ValueObject(Money)
