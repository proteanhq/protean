import fa_money  # noqa: F401

from protean import Aggregate
from protean.fields import ValueObject


class Order(Aggregate):
    price = ValueObject("Money")
