from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Edited")


class Account(Aggregate):
    name = String(max_length=50)


class Customer(Aggregate):
    name = String(max_length=50)
