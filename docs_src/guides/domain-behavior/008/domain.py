from datetime import UTC, datetime
from enum import Enum

from protean import (
    Aggregate,
    Domain,
    DomainService,
    Entity,
    Event,
    ValueObject,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import (
    DateTime,
    Dict,
    Float,
    HasMany,
    Identifier,
    Integer,
    List,
    String,
)
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)
    items = List(content_type=Dict)
    confirmed_at: DateTime(required=True)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = HasMany("OrderItem")
    status: String(choices=OrderStatus, default=OrderStatus.PENDING.value)
    payment_id: Identifier()

    @invariant.post
    def order_should_contain_items(self):
        if not self.items or len(self.items) == 0:
            raise ValidationError({"_entity": ["Order must contain at least one item"]})

    def quantities_by_product(self) -> dict[str, int]:
        """Total quantity per product, adding up lines for the same product."""
        totals: dict[str, int] = {}
        for item in self.items:
            totals[item.product_id] = totals.get(item.product_id, 0) + item.quantity
        return totals

    def confirm(self):
        self.status = OrderStatus.CONFIRMED.value
        self.raise_(
            OrderConfirmed(
                order_id=self.id,
                items=[
                    {"product_id": item.product_id, "quantity": item.quantity}
                    for item in self.items
                ],
                confirmed_at=datetime.now(UTC),
            )
        )


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer()
    price: Float()


class Warehouse(ValueObject, part_of="Inventory"):
    location: String()
    contact: String()


class StockReserved(Event, part_of="Inventory"):
    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    reserved_at: DateTime(required=True)


class Inventory(Aggregate):
    product_id: Identifier(required=True)
    quantity: Integer()
    warehouse = ValueObjectField(Warehouse)

    def reserve_stock(self, quantity: int):
        self.quantity -= quantity
        self.raise_(
            StockReserved(
                product_id=self.product_id,
                quantity=quantity,
                reserved_at=datetime.now(UTC),
            )
        )


# --8<-- [start:service]
class OrderPlacementService(DomainService, part_of=[Order, Inventory]):
    @classmethod
    def place_order(cls, order, inventories):
        for product_id, quantity in order.quantities_by_product().items():
            inventory = next(
                (i for i in inventories if i.product_id == product_id), None
            )
            if inventory is None or inventory.quantity < quantity:
                raise ValidationError({"_service": ["Product is out of stock"]})

        order.confirm()
        return order
        # --8<-- [end:service]


domain.init()
