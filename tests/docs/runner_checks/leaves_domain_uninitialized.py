# The aggregate names a child entity that does not exist, and the file never
# initializes its domain. It runs clean unless a loader calls init() after it.
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Broken")


class Basket(Aggregate):
    name: str | None = None
    items: list["Missing"] = field(default_factory=list)  # noqa: F821
