from protean import Aggregate
from protean.fields import Integer


class DailySales(Aggregate, database="reporting"):
    total = Integer()
