"""Fixture: a positional call of a subclass of an aggregate, which the added ``id`` shifts."""

from protean import Aggregate


class Order(Aggregate):
    name: str
    size: int | None = None


class LevelledOrder(Order):
    level: int


LevelledOrder("a", None, "b")
