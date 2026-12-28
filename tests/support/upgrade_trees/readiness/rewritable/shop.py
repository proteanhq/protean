"""A module with one form that the command rewrites and one left to the author."""

from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str


Order({"name": "x"})


@domain.aggregate
class Late:
    name: str
