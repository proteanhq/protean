# fmt: off
from protean import Aggregate, Domain
from protean.fields import String


class Customer(Aggregate):
    name = String(referenced_as="full_name")


class Supplier(Aggregate):
    title = String(referenced_as="heading")


def build():
    d = Domain(); d.register(Customer)
    return d
