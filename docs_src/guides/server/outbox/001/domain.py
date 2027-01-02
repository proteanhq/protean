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
from protean.fields import auto, field

domain = Domain(
    name="Shop",
    config={
        "outbox": {"enabled": True},
        "server": {"default_subscription_type": "stream"},
    },
)
# --8<-- [end:domain]


# --8<-- [start:inspect]
def print_abandoned():
    with domain.domain_context():
        repo = domain._get_outbox_repo("default")
        for msg in repo.find_abandoned(limit=500):
            print(msg.id, msg.stream_name, msg.last_error)


# --8<-- [end:inspect]


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    total: float


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    total: float


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        order = Order(order_id=command.order_id, total=command.total)
        order.raise_(OrderPlaced(order_id=order.order_id, total=order.total))
        current_domain.repository_for(Order).add(order)


domain.init()
