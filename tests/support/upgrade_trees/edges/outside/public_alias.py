from reexport import shop

from protean import Aggregate as Agg


@shop.aggregate
class Order(Agg):
    pass
