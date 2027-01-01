from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Sales")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[str] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    items: list[str]


class ReserveStock(Command, part_of=Order):
    order_id: OrderId


class ChargeCard(Command, part_of=Order):
    order_id: OrderId


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(order_id=command.order_id, items=command.items)
        current_domain.repository_for(Order).add(order)
        return order.order_id


# --8<-- [start:config]
# Domain-wide configuration
domain.config["command_processing"] = "sync"  # or "async"
domain.config["event_processing"] = "async"  # or "sync"


# Per-command control
def place_now(command):
    # Handle this command at once, even in an "async" domain
    return domain.process(command, asynchronous=False)


# --8<-- [end:config]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(place_now(PlaceOrder(order_id="ord-1", items=["book"])))  # ord-1
