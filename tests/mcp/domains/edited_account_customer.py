from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Edited")


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
