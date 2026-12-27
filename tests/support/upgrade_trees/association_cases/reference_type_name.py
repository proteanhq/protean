# ruff: noqa: F401
from protean import Domain, fields
from protean.fields import Reference, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=5)


@d.aggregate
class Order:
    slot = "buyer"


# The module's own name stops the pass from writing the dotted type, such as
# ``datetime.date``.
slot = "bound"
