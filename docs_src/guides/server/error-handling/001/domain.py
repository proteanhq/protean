from protean import Aggregate, Domain, Event, EventHandler, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Shop")

# --8<-- [start:model]
import logging

logger = logging.getLogger(__name__)


class Warehouse:
    """Stands in for the client of the warehouse API."""

    def __init__(self) -> None:
        self.online = True
        self.reserved: list[str] = []


warehouse = Warehouse()
alerts: list = []


class ExternalServiceUnavailable(Exception):
    """The warehouse API did not answer."""


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    sku: str = field(max_length=20)
    quantity: int


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    sku: str = field(max_length=20)
    quantity: int


def reserve_stock(event):
    """Call the warehouse API."""
    if not warehouse.online:
        raise ExternalServiceUnavailable("warehouse API timed out")
    if event.quantity <= 0:
        raise ValueError(f"cannot reserve {event.quantity} of {event.sku}")
    warehouse.reserved.append(event.sku)


def alert_ops_team(failure, message):
    """Page the operations team."""
    alerts.append((failure, message))


# --8<-- [end:model]


# --8<-- [start:handler]
class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        reserve_stock(event)

    @classmethod
    def handle_error(cls, exc, message):
        """Called when the handler raises an exception."""
        for failure in _each(exc):
            if isinstance(failure, ExternalServiceUnavailable):
                alert_ops_team(failure, message)
        # `{exc}` on a group prints a count and drops every cause.
        logger.error(
            "OrderEventHandler failed: %s",
            "; ".join(f"{type(f).__name__}: {f}" for f in _each(exc)),
        )


def _each(exc):
    """Yield each failure, flattening an exception group."""
    if isinstance(exc, BaseExceptionGroup):
        for inner in exc.exceptions:
            yield from _each(inner)
    else:
        yield exc


# --8<-- [end:handler]


def place_order(sku: str, quantity: int) -> Order:
    order = Order(sku=sku, quantity=quantity)
    order.raise_(OrderPlaced(order_id=order.order_id, sku=sku, quantity=quantity))
    current_domain.repository_for(Order).add(order)
    return order


domain.init()
