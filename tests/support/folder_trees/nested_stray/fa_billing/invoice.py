import fa_shop.sub.smod  # noqa: F401

from protean import Aggregate
from protean.fields import String


class Invoice(Aggregate):
    number = String()
