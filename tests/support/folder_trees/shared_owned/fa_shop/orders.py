from fa_shop.money import Money
from protean import Aggregate


class Order(Aggregate):
    name: str | None = None
    price: Money | None = None
