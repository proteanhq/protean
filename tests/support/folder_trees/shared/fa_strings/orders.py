import fa_money  # noqa: F401

from protean import Aggregate


class Order(Aggregate):
    price: "Money | None" = None  # noqa: F821
