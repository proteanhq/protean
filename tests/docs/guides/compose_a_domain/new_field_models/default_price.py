from protean import Aggregate
from protean.fields import Integer, String


class Product(Aggregate):
    name = String(max_length=50)
    price = Integer(default=0)
