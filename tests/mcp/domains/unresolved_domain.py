from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="McpUnresolved")


class Account(Aggregate):
    name: str | None = field(max_length=50, default=None)
    lines: list["NoSuchEntity"] = field(default_factory=list)  # noqa: F821
