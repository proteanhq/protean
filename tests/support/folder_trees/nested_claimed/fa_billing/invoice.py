from fa_shop.zcart import Cart  # noqa: F401

from protean import Aggregate
from protean.fields import String


class Invoice(Aggregate):
    number = String()
