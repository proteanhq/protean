from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Identifier, List, String

domain = Domain(name="Sales")


class Order(Aggregate):
    items: List(content_type=String)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)


# --8<-- [start:handler_timeout]
# Per-handler default (seconds or a timedelta)
class OrderCommandHandler(CommandHandler, part_of=Order, timeout=30):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        # A PlaceOrder sent with no deadline gets one 30 seconds out
        return command._metadata.headers.deadline


# --8<-- [end:handler_timeout]

domain.init()
