from fa_shop.zcart import Cart  # noqa: F401

from protean import Aggregate


class Invoice(Aggregate):
    number: str | None = None
