import fa_shop.sub.smod  # noqa: F401

from protean import Aggregate


class Invoice(Aggregate):
    number: str | None = None
