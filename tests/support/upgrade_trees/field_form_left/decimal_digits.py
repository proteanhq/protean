from protean import Aggregate
from protean.fields import Decimal

NONE = None


class Product(Aggregate):
    price = Decimal(precision=19)
    cost = Decimal(scale=2, required=True)
    weight = Decimal(0, 100, 19)
    margin = Decimal(precision=19, scale=None)
    total = Decimal(precision=19, scale=0, required=True)
    rate = Decimal(required=True)
    fee = Decimal(precision=19, scale=NONE)
