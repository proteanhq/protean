"""Elements declared under ``from __future__ import annotations``.

Each annotation in this module is a string until the class evaluates it.
"""

from __future__ import annotations

import enum

from protean import Aggregate, ValueObject
from protean.fields import Identifier, String, field


class Customer(Aggregate):
    name: str = field()
    count: int
    email: String(max_length=50, required=True)
    address: Address | None = None


class Tally(Aggregate):
    count: "int"  # noqa: UP037 - the quotes are the case under test
    total: "int" = field()  # noqa: UP037 - the quotes are the case under test


class Address(ValueObject):
    street: str


class Label(ValueObject):
    name: String(max_length=50, required=True)


def declare_a_field_of_an_unknown_type() -> type:
    class Broken(Aggregate):
        owner: Missing = field()  # noqa: F821 - the name is undefined on purpose

    return Broken


class Account(Aggregate):
    code: Identifier(identifier=True)


class Ticket(Aggregate):
    class Level(enum.StrEnum):
        LOW = "LOW"

    level: Level = field()


class Ledger(Aggregate):
    code: Identifier(identifier=True)


def declare_an_identifier_with_the_decorator(domain) -> type:
    @domain.aggregate
    class Ledger:
        code: Identifier(identifier=True)

    return Ledger


evaluations: list[str] = []


def counted_int() -> type:
    evaluations.append("int")
    return int


def declare_a_field_whose_annotation_counts_its_evaluations() -> type:
    class Counted(Aggregate):
        value: counted_int() = field()

    return Counted
