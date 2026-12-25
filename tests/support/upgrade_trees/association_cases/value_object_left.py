# ruff: noqa: F401
from protean import Domain
from protean.fields import (
    Auto,
    DateTime,
    Dict,
    HasMany,
    HasOne,
    Identifier,
    Integer,
    List,
    Reference,
    String,
    Text,
    ValueObject,
)

d = Domain()


@d.value_object
class Address:
    street = String(max_length=50)


class Plain:
    pass


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.entity(part_of=Customer)
class Line:
    name = String()


@d.aggregate
class Order:
    slot = "field"
