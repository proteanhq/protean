from fa_loose import Loose  # noqa: F401

from protean import Aggregate
from protean.fields import String


class Invoice(Aggregate):
    number = String()
