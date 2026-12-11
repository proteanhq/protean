from fa_shop.money import Money

from protean.core.aggregate import BaseAggregate
from protean.fields import String, ValueObject


class Invoice(BaseAggregate):
    number = String()
    total = ValueObject(Money)
