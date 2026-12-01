"""Compute default field values in a projection's ``defaults()`` method.

Usage:
    building = Building(building_id="BLD-001", name="Tower A", floors=4)
    # defaults() sets status to "DONE" for a 4-floor building.
"""

from enum import Enum

from protean import Domain
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


@domain.projection
class Building:
    """A building under construction or finished."""

    building_id: Identifier(identifier=True)
    name: String(max_length=50)
    floors: Integer()
    status: String(choices=BuildingStatus)

    def defaults(self):
        if not self.status:
            if self.floors == 4:
                self.status = BuildingStatus.DONE.value
            else:
                self.status = BuildingStatus.WIP.value


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


@domain.projection
class OrderSummary:
    """A read model of an order."""

    order_id: Identifier(identifier=True, required=True)
    customer_name: String(max_length=100, required=True)
    item_count: Integer(default=0)
    total_amount: Decimal(precision=19, scale=4, default=0)
    status: String(choices=OrderStatus, default=OrderStatus.PENDING.value)
    display_label: String(max_length=200)

    def defaults(self):
        if not self.display_label:
            self.display_label = f"Order {self.order_id} - {self.customer_name} ({self.item_count} items)"


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        building1 = Building(building_id="BLD-001", name="Tower A", floors=4)
        print(f"{building1.name}: {building1.status}")
        assert building1.status == "DONE"

        building2 = Building(building_id="BLD-002", name="Tower B", floors=2)
        print(f"{building2.name}: {building2.status}")
        assert building2.status == "WIP"

        building3 = Building(
            building_id="BLD-003", name="Tower C", floors=2, status="DONE"
        )
        print(f"{building3.name}: {building3.status}")
        assert building3.status == "DONE"

        order = OrderSummary(
            order_id="ORD-001",
            customer_name="Alice",
            item_count=3,
            total_amount=150,
        )
        print(f"Label: {order.display_label}")
        assert "Alice" in order.display_label

        print("Defaults projection working correctly!")
