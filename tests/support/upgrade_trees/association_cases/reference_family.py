# ruff: noqa: F401
from protean import Domain
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.aggregate(abstract=True)
class Base:
    slot = "base"


@d.aggregate
class Order(Base):
    slot = "order"
