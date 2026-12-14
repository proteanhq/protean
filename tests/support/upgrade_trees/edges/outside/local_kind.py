from outside.mylib import Entity  # noqa: F401
from pkgdomain import domain

from protean.core.aggregate import BaseAggregate


class Aggregate:
    pass


@domain.aggregate
class Order:
    pass


@domain.entity(part_of=Order)
class Line:
    pass


class Legacy(BaseAggregate):
    pass
