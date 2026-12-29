"""A domain with diagnostics at the warning and info levels.

- AGGREGATE_WITHOUT_COMMAND_HANDLER (warning): Order has no command handler.
- UNUSED_COMMAND (warning): PlaceOrder has no handler.
- EVENT_WITHOUT_DATA (info): OrderNudged has no fields.
"""

from protean import Aggregate, Command, Domain, Event
from protean.fields import field

domain = Domain(name="TEST25")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class PlaceOrder(Command, part_of=Order):
    name: str


class OrderNudged(Event, part_of=Order):
    pass
