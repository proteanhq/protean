from fa_shop import product

from protean import Aggregate
from protean.fields import List, ValueObject


class Referrer(Aggregate):
    prices = List(content_type=ValueObject(product.Money))
