"""A domain whose event handler reads through an event-store subscription.

Tests use it for the multi-worker single-writer guard. ``protean server
--workers N>1`` must refuse to start against this domain unless
``--allow-event-store-multiworker`` is passed. The handler reads directly from
the event store, and the event store has no cluster-wide ownership.
"""

from protean import Aggregate, Domain, Event, EventHandler
from protean.fields import field
from protean.server.subscription.profiles import SubscriptionType
from protean.utils.mixins import handle

domain = Domain(name="TEST31")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class OrderPlaced(Event, part_of=Order):
    name: str | None = None


class OrderEventHandler(
    EventHandler,
    part_of=Order,
    subscription_type=SubscriptionType.EVENT_STORE,
):
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass
