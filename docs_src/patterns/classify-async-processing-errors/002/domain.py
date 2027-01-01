import datetime
import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    Subscriber,
    handle,
)
from protean.core.projector import on

# --8<-- [start:subscriber_import]
# --8<-- [end:subscriber_import]
from protean.fields import auto, field
from protean.utils.eventing import Message
from protean.utils.globals import current_domain

# The error lists are the ones 001/domain.py defines. Its folder name has a
# hyphen, so it loads by file path.
_spec = importlib.util.spec_from_file_location(
    "classify_async_processing_errors_001",
    Path(__file__).parents[1] / "001/domain.py",
)
assert _spec is not None and _spec.loader is not None
_example = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _example
_spec.loader.exec_module(_example)

TRANSIENT_EXCEPTION_TYPES: tuple[type[Exception], ...] = (
    _example.TRANSIENT_EXCEPTION_TYPES
)
TRANSIENT_PATTERNS: tuple[str, ...] = _example.TRANSIENT_PATTERNS
DATA_ERROR_TYPES: tuple[type[Exception], ...] = _example.DATA_ERROR_TYPES
DATA_ERROR_PATTERNS: tuple[str, ...] = _example.DATA_ERROR_PATTERNS

logger = logging.getLogger(__name__)

domain = Domain(name="StorefrontWithMixin")


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_name: str
    items: list[dict[str, Any]] = field(default_factory=list)
    total: float


# --8<-- [start:mark_order_paid]
class MarkOrderPaid(Command, part_of="Order"):
    order_id: OrderId
    amount: float


# --8<-- [end:mark_order_paid]


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_name: str
    items: list[dict[str, Any]] = field(default_factory=list)
    total: float
    status: str = "new"

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_name=self.customer_name,
                items=self.items,
                total=self.total,
            )
        )


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(MarkOrderPaid)
    def mark_paid(self, command: MarkOrderPaid):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "paid"
        repo.add(order)


class OrderDashboard(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str
    total: float | None = None
    shipped_at: datetime.datetime | None = None


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    on_hand: int = 0
    reserved: int = 0

    def reserve(self, order_id, quantity):
        self.on_hand -= quantity
        self.reserved += quantity


# --8<-- [start:pagerduty]
class _PagerDuty:
    """Stand-in for the PagerDuty client. It records each incident."""

    def __init__(self):
        self.incidents = []

    def trigger(self, **incident):
        self.incidents.append(incident)


pagerduty = _PagerDuty()
# --8<-- [end:pagerduty]

stale_projection_alerts: list[tuple[str, Exception]] = []


def _alert_stale_projection(handler_name, exc, message):
    stale_projection_alerts.append((handler_name, exc))


# --8<-- [start:mixin]
# A handler or a projector gets a ``Message``. A subscriber gets the raw payload.
type FailedMessage = Message | dict[str, Any]


class ErrorClassificationMixin:
    """Classifies handler exceptions into transient, data, and logic errors.

    Subclasses override ``on_transient_error``, ``on_data_error``, or
    ``on_logic_error`` to customize behavior per handler.
    """

    _extra_transient_types: tuple = ()
    _extra_data_error_types: tuple = ()

    @classmethod
    def handle_error(cls, exc: Exception, message: FailedMessage) -> None:
        if cls._classify_transient(exc):
            cls.on_transient_error(exc, message)
        elif cls._classify_data_error(exc):
            cls.on_data_error(exc, message)
        else:
            cls.on_logic_error(exc, message)

    @classmethod
    def _classify_transient(cls, exc: Exception) -> bool:
        # Retrying re-runs every sibling that an idempotency marker does not
        # skip, so it only helps when all of them failed transiently.
        if isinstance(exc, ExceptionGroup):
            return all(cls._classify_transient(e) for e in exc.exceptions)
        types = TRANSIENT_EXCEPTION_TYPES + cls._extra_transient_types
        if isinstance(exc, types):
            return True
        msg = str(exc).lower()
        return any(p in msg for p in TRANSIENT_PATTERNS)

    @classmethod
    def _classify_data_error(cls, exc: Exception) -> bool:
        # A group means several sibling methods failed. One member blaming the
        # message data is enough, since a retry hits the same payload.
        if isinstance(exc, ExceptionGroup):
            return any(cls._classify_data_error(e) for e in exc.exceptions)
        types = DATA_ERROR_TYPES + cls._extra_data_error_types
        if isinstance(exc, types):
            return True
        msg = str(exc).lower()
        return any(p in msg for p in DATA_ERROR_PATTERNS)

    @classmethod
    def on_transient_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.warning("Transient error in %s: %s", cls.__name__, exc)

    @classmethod
    def on_data_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.error("Data error in %s: %s", cls.__name__, exc, exc_info=exc)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        logger.critical("Logic error in %s: %s", cls.__name__, exc, exc_info=exc)


# --8<-- [end:mixin]


# --8<-- [start:handler]
class InventoryEventHandler(
    ErrorClassificationMixin,
    EventHandler,
    part_of=Inventory,
    stream_category=Order.meta_.stream_category,
):
    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.get(item["product_id"])
            inventory.reserve(order_id=event.order_id, quantity=item["quantity"])
            repo.add(inventory)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_logic_error(exc, message)
        pagerduty.trigger(
            summary=f"Logic error in {cls.__name__}: {exc}",
            severity="critical",
        )


# --8<-- [end:handler]


# --8<-- [start:projector]
class ProjectorErrorMixin(ErrorClassificationMixin):
    """Elevated alerting for projector failures -- any non-transient error
    means the read model is stale and users see wrong data."""

    @classmethod
    def on_data_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_data_error(exc, message)
        _alert_stale_projection(cls.__name__, exc, message)

    @classmethod
    def on_logic_error(cls, exc: Exception, message: FailedMessage) -> None:
        super().on_logic_error(exc, message)
        _alert_stale_projection(cls.__name__, exc, message)


class OrderDashboardProjector(
    ProjectorErrorMixin,
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                status="placed",
                total=event.total,
            )
        )


# --8<-- [end:projector]


# --8<-- [start:subscriber]
class PaymentCompletedSubscriber(
    ErrorClassificationMixin,
    Subscriber,
    stream="payments::completed",
):
    def __call__(self, payload: dict) -> None:
        current_domain.process(
            MarkOrderPaid(order_id=payload["order_id"], amount=payload["amount"])
        )


# --8<-- [end:subscriber]

domain.init()
