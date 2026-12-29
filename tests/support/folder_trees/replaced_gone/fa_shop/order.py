from protean import Aggregate
from protean.fields import field


class Order(Aggregate):
    gone: list["Removed"] = field(default_factory=list)  # noqa: F821


class Order(Aggregate):  # noqa: F811
    name: str | None = None
