# ruff: noqa: F401
from uuid import UUID
from uuid import UUID as ID

import tokens

from protean import Aggregate
from protean.fields import Custom, Reference, field


class Customer(Aggregate):
    slot = "identifier"


class Order(Aggregate):
    customer = Reference(Customer)
