# --8<-- [start:atomic_change]
from protean import Aggregate, Domain, Entity, atomic_change, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="EncapsulateStateChangesRestructure")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int | None = field(min_value=1, default=None)
    unit_price: float | None = None

    @property
    def line_total(self) -> float:
        return self.quantity * self.unit_price


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    total: float = 0.0

    def restructure_order(self, new_items: list, new_total: float) -> None:
        """Replace all items and recalculate total atomically."""
        with atomic_change(self):
            self.items = []
            for item_data in new_items:
                self.items.append(OrderItem(**item_data))
            self.total = new_total
        # Invariants checked here, after all changes are applied

    @invariant.post
    def total_must_match_items(self):
        if self.total != sum(item.line_total for item in self.items):
            raise ValidationError({"total": ["Total must match the order items"]})


# --8<-- [end:atomic_change]

domain.init()
