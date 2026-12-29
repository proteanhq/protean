from fa_shop import product

from protean import Aggregate


class Referrer(Aggregate):
    price: product.Money | None = None
