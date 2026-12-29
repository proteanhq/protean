from fa_shop import product

from protean import Aggregate
from protean.fields import field


class Referrer(Aggregate):
    prices: list[product.Money] = field(default_factory=list)
