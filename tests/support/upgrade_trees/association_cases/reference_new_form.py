# ruff: noqa: F401
import uuid

from protean import Domain
from protean.fields import Auto, DateTime, Reference, auto, field

d = Domain()


@d.aggregate
class Customer:
    slot = "identifier"


@d.aggregate
class Order:
    buyer = Reference(Customer)
