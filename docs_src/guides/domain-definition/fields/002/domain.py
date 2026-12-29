# --8<-- [start:aggregate]
from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain(name="Ordering")


def utc_now():
    return datetime.now(UTC)


class Order(Aggregate):
    customer_name: str = field(max_length=100)  # simple
    placed_at: datetime = field(default_factory=utc_now)  # simple
    tags: list[str] = field(default_factory=list)  # container
    items: list["LineItem"] = field(default_factory=list)  # association


class LineItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
    quantity: int = field(min_value=1, default=1)
    price: float | None = field(min_value=0, default=None)


# --8<-- [end:aggregate]

domain.init()
