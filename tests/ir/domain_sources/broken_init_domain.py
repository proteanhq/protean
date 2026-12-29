from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="BrokenInit")


class Order(Aggregate):
    lines: list["NoSuchEntity"] = field(default_factory=list)  # noqa: F821
