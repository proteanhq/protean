# --8<-- [start:domain]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.fields import Float, Identifier

domain = Domain(
    name="Shop",
    config={"server": {"default_subscription_type": "stream"}},
)
# --8<-- [end:domain]


# --8<-- [start:inspect]
def print_abandoned():
    with domain.domain_context():
        repo = domain._get_outbox_repo("default")
        for msg in repo.find_abandoned(limit=500):
            print(msg.id, msg.stream_name, msg.last_error)


# --8<-- [end:inspect]


class Order(Aggregate):
    total: Float(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    total: Float(required=True)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    total: Float(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(id=command.order_id, total=command.total)
        order.raise_(OrderPlaced(order_id=order.id, total=order.total))
        current_domain.repository_for(Order).add(order)


domain.init()
