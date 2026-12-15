from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.fields import Identifier

domain = Domain(name="Shipping")


class OrderShipped(Event, part_of="Order"):
    order_id: Identifier(required=True)


class Order(Aggregate):
    def ship(self):
        self.raise_(OrderShipped(order_id=self.id))


# --8<-- [start:handle-error]
import logging

logger = logging.getLogger(__name__)


class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderShipped)
    def reduce_stock_for_order(self, event):
        # Event handling logic that might raise exceptions
        ...

    @classmethod
    def handle_error(cls, exc: Exception, message):
        """Custom error handling for event processing failures"""
        # Log the error
        logger.error(f"Failed to process event {message.metadata.headers.type}: {exc}")

        # Perform recovery operations
        # Example: store failed events for retry, trigger compensating actions, etc.


# --8<-- [end:handle-error]

domain.init()
