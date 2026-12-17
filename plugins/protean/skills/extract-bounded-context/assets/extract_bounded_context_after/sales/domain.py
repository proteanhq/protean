"""The sales domain after the split. It publishes OrderPlaced for fulfilment."""

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import Identifier, String

sales = Domain(name="Sales")
sales.config["command_processing"] = "sync"
sales.config["event_processing"] = "sync"
sales.config["server"]["default_subscription_type"] = "stream"
sales.config["brokers"]["events"] = {"provider": "inline"}
sales.config["outbox"]["external_brokers"] = ["events"]


class OrderPlaced(Event, part_of="Order", published=True):
    order_id = Identifier(required=True)
    customer_id = String(required=True)
    address = String(required=True)


class Order(Aggregate):
    customer_id = String(required=True, max_length=50)
    address = String(required=True, max_length=200)
    status = String(default="placed", max_length=20)

    def place(self) -> None:
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                address=self.address,
            )
        )


class PlaceOrder(Command, part_of="Order"):
    customer_id = String(required=True)
    address = String(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order(customer_id=command.customer_id, address=command.address)
        order.place()
        sales.repository_for(Order).add(order)


sales.init()
