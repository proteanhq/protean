# ruff: noqa: F401
from protean import Domain, Index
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


@d.aggregate
class Customer:
    slot = "identifier"


@d.aggregate
class Order:
    slot = "buyer"
