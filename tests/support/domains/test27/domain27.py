"""A domain with only info-level diagnostics.

- EVENT_WITHOUT_DATA (info): OrderNudged has no fields.
- The command handler keeps AGGREGATE_WITHOUT_COMMAND_HANDLER from firing.
- The handled command keeps UNUSED_COMMAND from firing.
"""

from protean import Aggregate, Command, CommandHandler, Domain, Event, EventHandler
from protean.fields import field
from protean.utils.mixins import handle

domain = Domain(name="TEST27")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class PlaceOrder(Command, part_of=Order):
    name: str


class OrderNudged(Event, part_of=Order):
    pass


class OrderHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderNudged)
    def on_nudged(self, event):
        pass
