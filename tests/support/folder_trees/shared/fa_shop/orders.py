from fa_base import Named
from fa_money import Money

from protean.fields import ValueObject


class Order(Named):
    price = ValueObject(Money)
