from protean import Aggregate
from protean.fields import String


class Order(Aggregate):
    name = String()
