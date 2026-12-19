from protean import Aggregate
from protean.fields import String


class Cart(Aggregate):
    name = String()
