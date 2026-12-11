"""A domain whose event handler reads through a stream subscription.

``event_store_domain.py`` is its counterpart. A stream subscription is safe
with many workers. ``protean server --workers N>1`` and
``Supervisor(num_workers=N)`` must start normally against this domain. Tests
use it for the guard's negative path with a handler that resolves to
``stream``. An empty domain has no handler for the guard to check.
"""

from protean import Domain
from protean.fields import String
from protean.server.subscription.profiles import SubscriptionType
from protean.utils.mixins import handle

domain = Domain(name="TEST31_STREAM")


@domain.aggregate
class Order:
    name = String(max_length=100)


@domain.event(part_of=Order)
class OrderPlaced:
    name = String()


@domain.event_handler(part_of=Order, subscription_type=SubscriptionType.STREAM)
class OrderStreamHandler:
    @handle(OrderPlaced)
    def on_placed(self, event):
        pass
