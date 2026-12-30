# --8<-- [start:aggregate]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shopping")


def _utc_now():
    return datetime.now(UTC)


class ShoppingCart(Aggregate):
    created_at: datetime = field(default_factory=_utc_now)
    currency: str = "USD"


# --8<-- [end:aggregate]

domain.init()
