from fa_shop.money import Money

from protean import Aggregate
from protean.fields import String, ValueObject


class Invoice(Aggregate):
    number = String()
    total = ValueObject(Money)
