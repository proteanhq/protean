from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String(max_length=50)
    status = String(max_length=10)
