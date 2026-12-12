"""Fixture: without the Protean plugin, ``field()`` with no default declares a required argument."""

from protean.core.aggregate import BaseAggregate
from protean.fields import field


class Customer(BaseAggregate):
    name: str = field()
    nickname: str = field(default="")


Customer(name="Ann")
Customer()  # E: Missing named argument "name" for "Customer"
