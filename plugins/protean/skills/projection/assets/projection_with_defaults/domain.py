"""Compute derived default field values in a projection's factory classmethod.

Usage:
    building = Building.build(building_id="BLD-001", name="Tower A", floors=4)
    # Building.build sets status to BuildingStatus.DONE for a 4-floor building.
"""

from decimal import Decimal
from enum import Enum

from protean import Domain, Projection
from protean.fields import field

domain = Domain()


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Projection):
    """A building under construction or finished."""

    building_id: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None

    @classmethod
    def build(
        cls,
        building_id: str,
        name: str,
        floors: int,
        status: BuildingStatus | None = None,
    ) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE
            else:
                status = BuildingStatus.WIP
        return cls(building_id=building_id, name=name, floors=floors, status=status)


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class OrderSummary(Projection):
    """A read model of an order."""

    order_id: str = field(identifier=True, max_length=36)
    customer_name: str = field(max_length=100)
    item_count: int = 0
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: OrderStatus = OrderStatus.PENDING
    display_label: str | None = field(max_length=200, default=None)

    @classmethod
    def for_order(
        cls,
        order_id: str,
        customer_name: str,
        item_count: int = 0,
        total_amount: Decimal = Decimal(0),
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


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        building1 = Building.build(building_id="BLD-001", name="Tower A", floors=4)
        print(f"{building1.name}: {building1.status.value}")
        assert building1.status is BuildingStatus.DONE

        building2 = Building.build(building_id="BLD-002", name="Tower B", floors=2)
        print(f"{building2.name}: {building2.status.value}")
        assert building2.status is BuildingStatus.WIP

        building3 = Building.build(
            building_id="BLD-003", name="Tower C", floors=2, status=BuildingStatus.DONE
        )
        print(f"{building3.name}: {building3.status.value}")
        assert building3.status is BuildingStatus.DONE

        order = OrderSummary.for_order(
            order_id="ORD-001",
            customer_name="Alice",
            item_count=3,
            total_amount=Decimal("150"),
        )
        print(f"Label: {order.display_label}")
        assert order.display_label == "Order ORD-001 - Alice (3 items)"

        given = OrderSummary.for_order(
            order_id="ORD-002", customer_name="Bob", display_label=""
        )
        print(f"Label: {given.display_label!r}")
        assert given.display_label == ""

        print("Factory projection working correctly!")
