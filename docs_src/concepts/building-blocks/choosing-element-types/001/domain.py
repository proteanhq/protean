from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain(name="ChoosingElementsShop")


# --8<-- [start:order]
import decimal
from datetime import UTC, datetime


class Order(Aggregate):
    order_number: str = field(max_length=20)
    customer_id: str
    status: str = field(choices=["pending", "confirmed", "shipped"], default="pending")
    total_amount: "Money | None" = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


# --8<-- [end:order]


# --8<-- [start:order_item]
class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: "Money | None" = None
    line_total: "Money | None" = None


# --8<-- [end:order_item]


# --8<-- [start:money]
class Money(ValueObject):
    amount: decimal.Decimal = field(precision=19, scale=4, min_value=0)
    currency: str = field(max_length=3)

    def add(self, other):
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(amount=self.amount + other.amount, currency=self.currency)


# --8<-- [end:money]


# --8<-- [start:entity_as_value_object]
# ❌ Bad: Treating entities like value objects
def process_order(order_item_data):
    # Creating new entity instead of referencing existing one
    item = OrderItem(**order_item_data)
    # Should retrieve existing entity by ID
    return item


# --8<-- [end:entity_as_value_object]

domain.init()
