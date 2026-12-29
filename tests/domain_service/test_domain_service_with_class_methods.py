from datetime import UTC, datetime
from enum import Enum
from uuid import uuid4

import pytest

from protean import Aggregate, DomainService, Entity, Event, ValueObject
from protean.fields import field


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class OrderConfirmed(Event, part_of="Order"):
    order_id: str
    confirmed_at: datetime


class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)
    status: OrderStatus = OrderStatus.PENDING
    payment_id: str | None = None

    def confirm(self):
        self.status = OrderStatus.CONFIRMED
        self.raise_(OrderConfirmed(order_id=self.id, confirmed_at=datetime.now(UTC)))


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int | None = None
    price: float | None = None


class Warehouse(ValueObject, part_of="Inventory"):
    location: str | None = None
    contact: str | None = None


class StockReserved(Event, part_of="Inventory"):
    product_id: str
    quantity: int
    reserved_at: datetime


class Inventory(Aggregate):
    product_id: str
    quantity: int | None = None
    warehouse: Warehouse | None = None

    def reserve_stock(self, quantity: int):
        self.quantity -= quantity
        self.raise_(
            StockReserved(
                product_id=self.product_id,
                quantity=quantity,
                reserved_at=datetime.now(UTC),
            )
        )


class OrderPlacementService(DomainService, part_of=[Order, Inventory]):
    @classmethod
    def place_order(cls, order: Order, inventories: list[Inventory]):
        for item in order.items:
            inventory = next(
                (i for i in inventories if i.product_id == item.product_id), None
            )
            if inventory is None or inventory.quantity < item.quantity:
                raise Exception("Product is out of stock")

            inventory.reserve_stock(item.quantity)

        order.confirm()

        return order, inventories


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItem)
    test_domain.register(OrderConfirmed)
    test_domain.register(Inventory)
    test_domain.register(Warehouse)
    test_domain.register(StockReserved)
    test_domain.register(OrderPlacementService)
    test_domain.init(traverse=False)


class TestOrderPlacement:
    def test_order_placement(self):
        order = Order(customer_id=str(uuid4()), payment_id=str(uuid4()))
        order.items.append(OrderItem(product_id=str(uuid4()), quantity=10, price=100))

        inventory = Inventory(
            product_id=order.items[0].product_id,
            quantity=100,
            warehouse=Warehouse(location="NYC", contact="John Doe"),
        )

        order, inventories = OrderPlacementService.place_order(order, [inventory])

        assert order.status == OrderStatus.CONFIRMED
        assert inventories[0].quantity == 90
        assert len(order._events) == 1
        assert isinstance(order._events[0], OrderConfirmed)
        assert len(inventory._events) == 1
        assert isinstance(inventory._events[0], StockReserved)
        assert inventory._events[0].quantity == 10
        assert inventory._events[0].product_id == order.items[0].product_id
        assert inventory._events[0].reserved_at is not None
