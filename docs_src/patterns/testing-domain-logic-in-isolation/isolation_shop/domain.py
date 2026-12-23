from datetime import UTC, datetime

from protean import Aggregate, Domain, Entity
from protean.exceptions import ValidationError
from protean.fields import (
    Auto,
    DateTime,
    Float,
    HasMany,
    Identifier,
    Integer,
    String,
)

domain = Domain(name="isolation_shop")


class Order(Aggregate):
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    status = String(max_length=20, default="draft")
    placed_at = DateTime()
    total = Float(default=0.0)
    items = HasMany("OrderItem")

    def place(self):
        if self.status != "draft":
            raise ValidationError({"status": ["Only draft orders can be placed"]})

        self.status = "placed"
        self.placed_at = datetime.now(UTC)


class OrderItem(Entity, part_of=Order):
    product_id = Identifier(required=True)
    quantity = Integer(required=True, min_value=1)
    unit_price = Float(required=True, min_value=0.0)


domain.init()
