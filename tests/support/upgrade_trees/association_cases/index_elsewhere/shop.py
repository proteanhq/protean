from protean import Aggregate, Domain
from protean.fields import Reference, String

d = Domain()


class Customer(Aggregate):
    code = String(identifier=True, max_length=5)


class Order(Aggregate):
    buyer = Reference(Customer)
