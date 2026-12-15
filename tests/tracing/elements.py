from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    Projection,
    Projector,
)
from protean.core.aggregate import apply
from protean.core.projector import on
from protean.exceptions import ObjectNotFoundError
from protean.fields import Float, Identifier, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer = String(required=True)
    amount = Float(required=True)


class OrderConfirmed(Event, part_of="Order"):
    order_id = Identifier(required=True)


class OrderShipped(Event, part_of="Order"):
    order_id = Identifier(required=True)
    tracking_number = String(required=True)


class PlaceOrder(Command, part_of="Order"):
    order_id = Identifier(identifier=True)
    customer = String(required=True)
    amount = Float(required=True)


class ConfirmOrder(Command, part_of="Order"):
    order_id = Identifier(identifier=True)


class ShipOrder(Command, part_of="Order"):
    order_id = Identifier(identifier=True)
    tracking_number = String(required=True)


class Order(Aggregate, event_sourced=True):
    order_id = Identifier(identifier=True)
    customer = String(required=True)
    amount = Float(required=True)
    status = String(default="PENDING")
    tracking_number = String()

    @classmethod
    def place(cls, order_id: str, customer: str, amount: float) -> "Order":
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderPlaced(order_id=order_id, customer=customer, amount=amount))
        return order

    def confirm(self) -> None:
        self.raise_(OrderConfirmed(order_id=self.order_id))

    def ship(self, tracking_number: str) -> None:
        self.raise_(
            OrderShipped(order_id=self.order_id, tracking_number=tracking_number)
        )

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.customer = event.customer
        self.amount = event.amount
        self.status = "PLACED"

    @apply
    def on_confirmed(self, event: OrderConfirmed) -> None:
        self.status = "CONFIRMED"

    @apply
    def on_shipped(self, event: OrderShipped) -> None:
        self.status = "SHIPPED"
        self.tracking_number = event.tracking_number


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def handle_place(self, command: PlaceOrder) -> str:
        order = Order.place(
            order_id=command.order_id,
            customer=command.customer,
            amount=command.amount,
        )
        current_domain.repository_for(Order).add(order)
        return order.order_id

    @handle(ConfirmOrder)
    def handle_confirm(self, command: ConfirmOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)

    @handle(ShipOrder)
    def handle_ship(self, command: ShipOrder) -> None:
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship(command.tracking_number)
        repo.add(order)


# One PlaceOrder yields the causal chain PlaceOrder, OrderPlaced, ConfirmOrder,
# OrderConfirmed.
class OrderPlacedAutoConfirmHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        current_domain.process(
            ConfirmOrder(order_id=event.order_id),
            asynchronous=False,
        )


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer = String()
    amount = Float()
    status = String(default="PENDING")


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        summary = OrderSummary(
            order_id=event.order_id,
            customer=event.customer,
            amount=event.amount,
            status="PLACED",
        )
        current_domain.repository_for(OrderSummary).add(summary)

    @on(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        repo = current_domain.repository_for(OrderSummary)
        try:
            summary = repo.get(event.order_id)
            summary.status = "CONFIRMED"
            repo.add(summary)
        except ObjectNotFoundError:
            pass

    @on(OrderShipped)
    def on_order_shipped(self, event: OrderShipped) -> None:
        repo = current_domain.repository_for(OrderSummary)
        try:
            summary = repo.get(event.order_id)
            summary.status = "SHIPPED"
            repo.add(summary)
        except ObjectNotFoundError:
            pass
