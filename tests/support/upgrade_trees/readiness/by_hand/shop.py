"""A module whose one old form is left to the author."""

from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Order(Aggregate):
    name: str


Order({"name": "x"})
