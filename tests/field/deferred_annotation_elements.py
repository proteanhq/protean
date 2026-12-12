"""Elements declared under ``from __future__ import annotations``.

Each annotation in this module is a string until the class evaluates it.
"""

from __future__ import annotations

from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.fields import String, field


class Customer(BaseAggregate):
    name: str = field()
    count: int
    email: String(max_length=50, required=True)
    address: Address | None = None


class Address(BaseValueObject):
    street: str


class Label(BaseValueObject):
    name: String(max_length=50, required=True)


def declare_a_field_of_an_unknown_type() -> type:
    class Broken(BaseAggregate):
        owner: Missing = field()  # noqa: F821 - the name is undefined on purpose

    return Broken
