from protean import Aggregate
from protean.fields import Custom, Decimal


class Invoice(Aggregate):
    x = Custom(Decimal)
    y = Decimal()
