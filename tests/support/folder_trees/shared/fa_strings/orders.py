import fa_money  # noqa: F401

from protean.core.aggregate import BaseAggregate
from protean.fields import ValueObject


class Order(BaseAggregate):
    price = ValueObject("Money")
