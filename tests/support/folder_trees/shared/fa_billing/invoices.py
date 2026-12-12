from fa_base import Named
from fa_money import Money

from protean.fields import ValueObject


class Invoice(Named):
    total = ValueObject(Money)
