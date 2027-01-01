"""Fixture: the constructor that mypy reads from the fields of an aggregate."""

from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    name: str = field(max_length=50)
    qty: int = 0


Order(name="a")
Order(name="a", qty=1)
Order(qty=1)  # E: call-arg
Order(name="a", qyt=1)  # E: call-arg
