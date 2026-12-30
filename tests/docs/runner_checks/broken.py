# The aggregate names a child entity that does not exist. Declaring it
# succeeds. Only initializing the domain fails, when Protean resolves the
# reference.
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Broken")


class Basket(Aggregate):
    name: str | None = None
    items: list["Missing"] = field(default_factory=list)  # noqa: F821


domain.init()
