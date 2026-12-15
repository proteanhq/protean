from fa_shop.money import Money
from protean import Aggregate
from protean.fields import String, ValueObject


class Order(Aggregate):
    name = String()
    price = ValueObject(Money)
