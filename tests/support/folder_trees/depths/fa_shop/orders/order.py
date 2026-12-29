from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    name: str
    items: list["Item"] = field(default_factory=list)  # noqa: F821
