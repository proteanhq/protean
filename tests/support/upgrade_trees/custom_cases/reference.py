# ruff: noqa: F401
from uuid import UUID

from protean import Aggregate
from protean.fields import Custom, Reference


class Customer(Aggregate):
    slot = "identifier"


class Order(Aggregate):
    customer = Reference(Customer)
