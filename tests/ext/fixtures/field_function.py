"""Fixture: a field declared by its annotation and ``field()`` types as the annotation."""

from protean.core.aggregate import BaseAggregate
from protean.fields import field


class Customer(BaseAggregate):
    name: str = field()
    tags: list[str] = field(default_factory=list)


customer = Customer(name="Ann")
reveal_type(customer.name)  # E: Revealed type is "builtins.str"
reveal_type(customer.tags)  # E: Revealed type is "builtins.list[builtins.str]"
