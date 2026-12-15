from fa_shop import product

from protean import Aggregate
from protean.fields import ValueObject


class Referrer(Aggregate):
    price = ValueObject(product.Money)
