import fa_boot  # noqa: F401

from protean import Aggregate


class Order(Aggregate):
    name: str | None = None
