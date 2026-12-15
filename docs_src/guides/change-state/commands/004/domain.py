from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import Identifier, List, String

domain = Domain(name="Sales")


class Order(Aggregate):
    items: List(content_type=String)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(required=True)
    items: List(content_type=String, required=True)


class ReserveStock(Command, part_of=Order):
    order_id: Identifier(required=True)


class ChargeCard(Command, part_of=Order):
    order_id: Identifier(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(id=command.order_id, items=command.items)
        current_domain.repository_for(Order).add(order)
        return order.id


# --8<-- [start:config]
# Domain-wide configuration
domain.config["command_processing"] = "sync"  # or "async"
domain.config["event_processing"] = "async"  # or "sync"


# Per-command control
def place_now(command):
    # Handle this command at once, even in an "async" domain
    return domain.process(command, asynchronous=False)


# --8<-- [end:config]


if __name__ == "__main__":
    domain.init()
    with domain.domain_context():
        print(place_now(PlaceOrder(order_id="ord-1", items=["book"])))  # ord-1
