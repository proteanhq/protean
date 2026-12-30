# --8<-- [start:model]
from typing import Any

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Subscriber,
    apply,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="MyApp", config={"command_processing": "sync"})


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class InventoryReserved(Event, part_of="Order"):
    order_id: OrderId


class PaymentConfirmed(Event, part_of="Order"):
    order_id: OrderId


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "NEW"

    @apply
    def when_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.customer_id = event.customer_id
        self.items = event.items
        self.status = "PLACED"

    @apply
    def when_reserved(self, event: InventoryReserved) -> None:
        self.status = "RESERVED"

    @apply
    def when_paid(self, event: PaymentConfirmed) -> None:
        self.status = "PAID"


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class ReserveInventory(Command, part_of=Order):
    order_id: OrderId


class ConfirmPayment(Command, part_of=Order):
    order_id: OrderId


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        order = Order()
        order.raise_(
            OrderPlaced(
                order_id=order.order_id,
                customer_id=command.customer_id,
                items=command.items,
            )
        )
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(ReserveInventory)
    def reserve(self, command: ReserveInventory):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.raise_(InventoryReserved(order_id=order.order_id))
        repo.add(order)

    @handle(ConfirmPayment)
    def confirm_payment(self, command: ConfirmPayment):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.raise_(PaymentConfirmed(order_id=order.order_id))
        repo.add(order)


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced) -> None:
        current_domain.process(ReserveInventory(order_id=event.order_id))


# --8<-- [end:model]


# --8<-- [start:endpoint]
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header
from pydantic import BaseModel

router = APIRouter()


class PlaceOrderRequest(BaseModel):
    customer_id: str
    items: list[dict]


@router.post("/orders", status_code=201)
def place_order(
    body: PlaceOrderRequest,
    x_correlation_id: Annotated[str | None, Header()] = None,
):
    # Fallback: generate at the API boundary
    correlation_id = x_correlation_id or uuid4().hex
    order_id = domain.process(
        PlaceOrder(**body.model_dump()),
        correlation_id=correlation_id,
    )
    return {"order_id": order_id, "correlation_id": correlation_id}


# --8<-- [end:endpoint]


# --8<-- [start:subscriber]
class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, message: dict) -> None:
        # A message from a system outside Protean may have no domain metadata,
        # a null one, or a blank correlation ID
        metadata = message.get("metadata") or {}
        domain_metadata = metadata.get("domain") or {}
        correlation_id = domain_metadata.get("correlation_id") or None

        current_domain.process(
            ConfirmPayment(order_id=message["data"]["order_id"]),
            correlation_id=correlation_id,
        )


# --8<-- [end:subscriber]

domain.init()
