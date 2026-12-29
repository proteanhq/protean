"""Fixture: a constructor call that passes the ``id`` Protean adds to an aggregate."""

from protean import Aggregate


class Order(Aggregate):
    name: str


Order(name="a", id="1")
