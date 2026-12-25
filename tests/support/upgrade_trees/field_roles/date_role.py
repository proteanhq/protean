from protean import Aggregate
from protean.fields import Date


class Order(Aggregate):
    placed_on = Date(auto_now_add=True)
