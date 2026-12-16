from protean import Aggregate
from protean.fields import String


class Customer(Aggregate):
    name = String()
