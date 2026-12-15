# --8<-- [start:create_and_place]
from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity, Event
from protean.fields import Auto, DateTime, Float, HasMany, Identifier, Integer, String

domain = Domain(name="EncapsulateStateChangesPlacement")


class OrderItem(Entity, part_of="Order"):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1)
    unit_price: Float()

    @property
    def line_total(self) -> float:
        return self.quantity * self.unit_price


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    total: Float()
    placed_at: DateTime()


class Order(Aggregate):
    order_id: Auto(identifier=True)
    items = HasMany(OrderItem)
    status: String(default="draft")
    total: Float()
    placed_at: DateTime()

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
