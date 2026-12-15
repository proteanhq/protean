from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String(max_length=50, unique=True)
    status = String(max_length=10, unique=True)
