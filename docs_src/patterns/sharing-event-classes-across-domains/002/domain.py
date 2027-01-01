from typing import Any

from protean import Aggregate, Domain, Entity, Event
from protean.fields import auto, field

domain = Domain(name="Ordering")


# --8<-- [start:publisher]
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    items: list[Any]
    total: float


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(default_factory=list)
    total: float = 0.0

    def place(self):
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
                total=self.total,
            )
        )


# --8<-- [end:publisher]


# --8<-- [start:publisher_test]
class TestOrderPlacedContract:
    """Verify that OrderPlaced events conform to the published schema."""

    def test_order_placed_has_required_fields(self, test_domain):
        order = Order(
            customer_id="cust-123",
            total=100.0,
        )
        order.items.append(OrderItem(product_id="prod-1", quantity=2))
        order.place()

        event = order._events[0]
        event_dict = event.to_dict()

        # Verify contract fields exist and have correct types
        assert "order_id" in event_dict
        assert isinstance(event_dict["order_id"], str)
        assert "customer_id" in event_dict
        assert isinstance(event_dict["customer_id"], str)
        assert "items" in event_dict
        assert isinstance(event_dict["items"], list)
        assert "total" in event_dict
        assert isinstance(event_dict["total"], (int, float))


# --8<-- [end:publisher_test]

domain.init()
