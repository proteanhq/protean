from protean import Aggregate, Domain, Index
from protean.fields import Reference, String

d = Domain()


class Customer(Aggregate):
    code = String(identifier=True, max_length=5)


class Base(Aggregate, abstract=True):
    buyer = Reference(Customer)
    note = String()


class Order(Base, indexes=[Index("buyer_code")]):
    name = String(max_length=5)
