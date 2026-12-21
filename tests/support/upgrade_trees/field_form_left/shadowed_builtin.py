from protean import Aggregate
from protean.fields import Integer, List, String


class Order(Aggregate):
    str = Integer(default=1)
    name = String(max_length=10)
    tags = List(content_type=Integer)


list = None
