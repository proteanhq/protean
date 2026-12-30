from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="isolation_shop")


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str
    status: str = field(max_length=20, default="draft")
    placed_at: datetime | None = None
    total: float = 0.0
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)

    def place(self):
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be placed"]})

        self.status = "placed"
        self.placed_at = datetime.now(UTC)


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: float = field(min_value=0.0)


domain.init()
