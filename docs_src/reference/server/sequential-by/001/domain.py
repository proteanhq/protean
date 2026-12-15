from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    handle,
)
from protean.fields import Boolean, Float, Identifier

domain = Domain(name="Shop")


# --8<-- [start:order_model]
class Order(Aggregate):
    client_id: Identifier(required=True)
    total: Float(required=True)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    client_id: Identifier(required=True)
    total: Float(required=True)


# --8<-- [end:order_model]


# --8<-- [start:event_handler]
class OrderEventHandler(EventHandler, part_of=Order, sequential_by="client_id"):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced) -> None: ...


# --8<-- [end:event_handler]


# --8<-- [start:product_model]
from protean.core.projector import on
from protean.fields import String


class Product(Aggregate):
    name: String(required=True)


class ProductCreated(Event, part_of=Product):
    product_id: Identifier(required=True)
    name: String(required=True)


class ProductActivated(Event, part_of=Product):
    product_id: Identifier(required=True)


class ProductSummary(Projection):
    product_id: Identifier(identifier=True)
    name: String()
    active: Boolean(default=False)


# --8<-- [end:product_model]


# --8<-- [start:projector]
class ProductSummaryProjector(
    Projector,
    projector_for=ProductSummary,
    aggregates=[Product],
    sequential_by="product_id",
):
    @on(ProductCreated)
    def on_created(self, event: ProductCreated) -> None: ...

    @on(ProductActivated)
    def on_activated(self, event: ProductActivated) -> None: ...


# --8<-- [end:projector]


# --8<-- [start:payment_model]
class Payment(Aggregate):
    order_id: Identifier(required=True)


class PaymentConfirmed(Event, part_of=Payment):
    order_id: Identifier(required=True)


# --8<-- [end:payment_model]


# --8<-- [start:process_manager]
class OrderFulfillment(ProcessManager, sequential_by=True):
    order_id = Identifier(identifier=True)

    @handle(PaymentConfirmed, start=True, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None: ...


# --8<-- [end:process_manager]

domain.init()
