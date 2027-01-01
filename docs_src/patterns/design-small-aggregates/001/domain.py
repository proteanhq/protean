from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Projection,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="SmallAggregatesIdentity")
domain.config["command_processing"] = "sync"


# --8<-- [start:order]
type OrderId = str


# Pattern: Order references Customer by identity
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str  # Just the identity
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    status: str = "pending"
    total: float = 0.0


# --8<-- [end:order]


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)


# --8<-- [start:command]
class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    customer_id: str
    customer_name: str  # Included by the caller
    customer_email: str  # Included by the caller
    items: list[Any]


# --8<-- [end:command]


# --8<-- [start:read_model]
from protean.exceptions import ValidationError


class CustomerCreditView(Projection):
    customer_id: str = auto(identifier=True)
    credit_status: str = "active"


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # Check customer's credit status via a read model
        customer_view = current_domain.repository_for(CustomerCreditView).get(
            command.customer_id
        )

        if customer_view.credit_status == "suspended":
            raise ValidationError({"customer_id": ["Customer credit is suspended"]})

        order = Order.from_dict(
            {
                "order_id": command.order_id,
                "customer_id": command.customer_id,
                "items": command.items,
            }
        )
        current_domain.repository_for(Order).add(order)


# --8<-- [end:read_model]

domain.init()
