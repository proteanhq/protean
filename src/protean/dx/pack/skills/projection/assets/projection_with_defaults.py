"""Compute derived default field values in a projection's factory classmethod.

Usage:
    building = Building.build(building_id="BLD-001", name="Tower A", floors=4)
    # Building.build sets status to "DONE" for a 4-floor building.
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

    @classmethod
    def build(
        cls, building_id: str, name: str, floors: int, status: str | None = None
    ) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE.value
            else:
                status = BuildingStatus.WIP.value
        return cls(building_id=building_id, name=name, floors=floors, status=status)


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

    @classmethod
    def for_order(
        cls,
        order_id: str,
        customer_name: str,
        item_count: int = 0,
        total_amount: float = 0,
        display_label: str | None = None,
    ) -> "OrderSummary":
        if display_label is None:
            display_label = f"Order {order_id} - {customer_name} ({item_count} items)"
        return cls(
            order_id=order_id,
            customer_name=customer_name,
            item_count=item_count,
            total_amount=total_amount,
            display_label=display_label,
        )


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        building1 = Building.build(building_id="BLD-001", name="Tower A", floors=4)
        print(f"{building1.name}: {building1.status}")
        assert building1.status == "DONE"

        building2 = Building.build(building_id="BLD-002", name="Tower B", floors=2)
        print(f"{building2.name}: {building2.status}")
        assert building2.status == "WIP"

        building3 = Building.build(
            building_id="BLD-003", name="Tower C", floors=2, status="DONE"
        )
        print(f"{building3.name}: {building3.status}")
        assert building3.status == "DONE"

        order = OrderSummary.for_order(
            order_id="ORD-001",
            customer_name="Alice",
            item_count=3,
            total_amount=150,
        )
        print(f"Label: {order.display_label}")
        assert order.display_label == "Order ORD-001 - Alice (3 items)"

        given = OrderSummary.for_order(
            order_id="ORD-002", customer_name="Bob", display_label=""
        )
        print(f"Label: {given.display_label!r}")
        assert given.display_label == ""

        print("Factory projection working correctly!")
