from protean import Aggregate, Domain
from protean.fields import Integer, String

domain = Domain(name="Shop")


class Order(Aggregate):
    name = String(max_length=50)
    discount = Integer()
