from protean import Aggregate
from protean.fields import String

from .domain import domain  # noqa: F401


class Account(Aggregate):
    name = String(max_length=50)


class Customer(Aggregate):
    name = String(max_length=50)
