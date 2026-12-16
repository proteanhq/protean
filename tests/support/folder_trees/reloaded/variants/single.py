from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

domain = Domain(name="Single")


class Order(Aggregate):
    name = String()


class OrderModel(DatabaseModel, part_of=Order):
    pass
