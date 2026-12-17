from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Lonely")


class Order(Aggregate):
    name = String()
