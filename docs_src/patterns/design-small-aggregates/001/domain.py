from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Projection,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import Auto, Float, HasMany, Identifier, Integer, List, String
from protean.utils.globals import current_domain

domain = Domain(name="SmallAggregatesIdentity")
domain.config["command_processing"] = "sync"


# --8<-- [start:order]
# Pattern: Order references Customer by identity
class Order(Aggregate):
    order_id: Auto(identifier=True)
    customer_id: Identifier(required=True)  # Just the identity
    items = HasMany("OrderItem")
    status: String(default="pending")
    total: Float(default=0.0)


# --8<-- [end:order]


class OrderItem(Entity, part_of=Order):
    product_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


# --8<-- [start:command]
class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    customer_id: Identifier(required=True)
    customer_name: String(required=True)  # Included by the caller
    customer_email: String(required=True)  # Included by the caller
    items: List(required=True)


# --8<-- [end:command]


class CustomerCreditView(Projection):
    customer_id: Identifier(identifier=True)
    credit_status: String(default="active")


# --8<-- [start:read_model]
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
