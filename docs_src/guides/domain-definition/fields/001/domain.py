# --8<-- [start:aggregate]
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalogue")


def utc_now():
    return datetime.now(UTC)


class Product(Aggregate):
    name: str = field(max_length=100)
    price: float | None = field(min_value=0, default=None)
    created_at: datetime = field(default_factory=utc_now)


# --8<-- [end:aggregate]

domain.init()
