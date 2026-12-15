from protean import Aggregate
from protean.fields import Integer, String


class Order(Aggregate):
    name = String(max_length=50)
    discount = Integer()
