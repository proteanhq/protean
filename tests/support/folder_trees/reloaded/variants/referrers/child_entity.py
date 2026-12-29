from fa_shop import product

from protean import Aggregate
from protean.fields import field


class Referrer(Aggregate):
    parts: list[product.Part] = field(default_factory=list)
