# The aggregate names a child entity that does not exist, so init() fails.
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Broken")


class Basket(Aggregate):
    items: list["Missing"] = field(default_factory=list)  # noqa: F821


domain.init()
