from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import field

domain = Domain(name="Sales")


class Order(Aggregate):
    items: list[str] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


# --8<-- [start:handler_timeout]
# Per-handler default (seconds or a timedelta)
class OrderCommandHandler(CommandHandler, part_of=Order, timeout=30):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        # A PlaceOrder sent with no deadline gets one 30 seconds out
        return command._metadata.headers.deadline


# --8<-- [end:handler_timeout]

domain.init()
