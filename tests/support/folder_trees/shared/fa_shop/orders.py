from fa_base import Named
from fa_money import Money


class Order(Named):
    price: Money | None = None
