from protean import Aggregate
from protean.fields import field

from .domain import domain  # noqa: F401


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
