from fa_shop.money import Money

from protean import Aggregate


class Invoice(Aggregate):
    number: str | None = None
    total: Money | None = None
