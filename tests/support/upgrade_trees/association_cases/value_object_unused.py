# ruff: noqa: F401
from protean import Domain
from protean.fields import ValueObject

d = Domain()


@d.value_object
class Address:
    street: str


slot = "use"
