# --8<-- [start:create_and_place]
from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity, Event
from protean.fields import auto, field

domain = Domain(name="EncapsulateStateChangesPlacement")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int | None = field(min_value=1, default=None)
    unit_price: float | None = None

    @property
    def line_total(self) -> float:
        return self.quantity * self.unit_price


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    total: float | None = None
    placed_at: datetime | None = None


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float | None = None
    placed_at: datetime | None = None

    @classmethod
    def create(cls, items: list[OrderItem], total: float | None = None) -> "Order":
        """Factory: create a draft order, with the total summed from the items."""
        if total is None:
            total = sum(item.line_total for item in items)
        return cls(items=items, total=total)

    def place(self):
        """Business operation: place the order."""
        self.status = "placed"
        self.placed_at = datetime.now(UTC)
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                total=self.total,
                placed_at=self.placed_at,
            )
        )


# --8<-- [end:create_and_place]

domain.init()
