"""Run the order fulfillment saga with no handler marked end=True, so it never closes.

Usage:
    from saga_before_unclosed.domain import PlaceOrder, domain

    with domain.domain_context():
        # Runs the saga to "fulfilled", which never closes it
        domain.process(
            PlaceOrder(order_id="ORD-001", customer_id="CUST-1", total=100.0)
        )
        # Over the limit: payment fails and the saga compensates, still open
        domain.process(
            PlaceOrder(order_id="ORD-002", customer_id="CUST-1", total=900.0)
        )
"""

from decimal import Decimal as D

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    ProcessManager,
    current_domain,
    handle,
)
from protean.exceptions import ObjectNotFoundError
from protean.fields import Decimal, Identifier, String

domain = Domain(name="ecommerce")

domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"

PAYMENT_LIMIT = 500.0


class PlaceOrder(Command, part_of="Order"):
    """A request to place an order, under an order id the caller chooses."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


class CreateReservation(Command, part_of="Inventory"):
    """A request to reserve stock for an order."""

    order_id: Identifier(required=True)


class RequestPayment(Command, part_of="Payment"):
    """A request to charge an order once its stock is reserved."""

    order_id: Identifier(required=True)
    amount: Decimal(precision=19, scale=4, required=True)


class CreateShipment(Command, part_of="Shipping"):
    """A request to ship an order once its payment is confirmed."""

    order_id: Identifier(required=True)


class CancelReservation(Command, part_of="Inventory"):
    """A compensating request to release a stock reservation."""

    reservation_id: Identifier(required=True)


class CancelOrder(Command, part_of="Order"):
    """A compensating request to cancel an order."""

    order_id: Identifier(required=True)


class OrderPlaced(Event, part_of="Order"):
    """A customer placed an order."""

    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)


class StockReserved(Event, part_of="Inventory"):
    """Stock was reserved for an order."""

    order_id: Identifier(required=True)
    reservation_id: Identifier(required=True)


class PaymentConfirmed(Event, part_of="Payment"):
    """Payment for an order was confirmed."""

    order_id: Identifier(required=True)
    payment_id: Identifier(required=True)


class PaymentFailed(Event, part_of="Payment"):
    """Payment for an order failed."""

    order_id: Identifier(required=True)
    reason: String(required=True)


class ShipmentDispatched(Event, part_of="Shipping"):
    """The shipment for an order was dispatched."""

    order_id: Identifier(required=True)
    tracking_id: Identifier(required=True)


class Order(Aggregate):
    """A customer's purchase."""

    customer_id: Identifier(required=True)
    total: Decimal(precision=19, scale=4, required=True)
    status: String(default="new")

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: D) -> "Order":
        order = cls(id=order_id, customer_id=customer_id, total=total, status="placed")
        order.raise_(
            OrderPlaced(order_id=order.id, customer_id=customer_id, total=total)
        )
        return order

    def cancel(self) -> None:
        self.status = "cancelled"


class Inventory(Aggregate):
    """The one stock reservation for an order."""

    order_id: Identifier(identifier=True)
    status: String(default="reserved")

    @classmethod
    def reserve(cls, order_id: str) -> "Inventory":
        reservation = cls(order_id=order_id)
        reservation.report_reserved()
        return reservation

    def report_reserved(self) -> None:
        self.raise_(StockReserved(order_id=self.order_id, reservation_id=self.order_id))

    def release(self) -> None:
        self.status = "released"


class Payment(Aggregate):
    """The one payment for an order."""

    order_id: Identifier(identifier=True)
    amount: Decimal(precision=19, scale=4, required=True)
    status: String(default="pending")

    @classmethod
    def charge(cls, order_id: str, amount: D) -> "Payment":
        status = "failed" if amount > PAYMENT_LIMIT else "confirmed"
        payment = cls(order_id=order_id, amount=amount, status=status)
        payment.report_outcome()
        return payment

    def report_outcome(self) -> None:
        if self.status == "failed":
            self.raise_(
                PaymentFailed(order_id=self.order_id, reason="amount over the limit")
            )
        else:
            self.raise_(
                PaymentConfirmed(order_id=self.order_id, payment_id=self.order_id)
            )


class Shipping(Aggregate):
    """The one shipment for an order."""

    order_id: Identifier(identifier=True)
    status: String(default="dispatched")

    @classmethod
    def dispatch(cls, order_id: str) -> "Shipping":
        shipment = cls(order_id=order_id)
        shipment.report_dispatched()
        return shipment

    def report_dispatched(self) -> None:
        self.raise_(
            ShipmentDispatched(order_id=self.order_id, tracking_id=self.order_id)
        )


class OrderCommandHandler(CommandHandler, part_of=Order):
    """Handles the commands that change an Order."""

    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        repository = current_domain.repository_for(Order)
        try:
            repository.get(command.order_id)
        except ObjectNotFoundError:
            order = Order.place(command.order_id, command.customer_id, command.total)
            repository.add(order)

    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder) -> None:
        repository = current_domain.repository_for(Order)
        order = repository.get(command.order_id)
        order.cancel()
        repository.add(order)


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Handles the commands the saga sends to Inventory."""

    @handle(CreateReservation)
    def create_reservation(self, command: CreateReservation) -> None:
        repository = current_domain.repository_for(Inventory)
        try:
            reservation = repository.get(command.order_id)
        except ObjectNotFoundError:
            reservation = Inventory.reserve(command.order_id)
        else:
            reservation.report_reserved()
        repository.add(reservation)

    @handle(CancelReservation)
    def cancel_reservation(self, command: CancelReservation) -> None:
        repository = current_domain.repository_for(Inventory)
        reservation = repository.get(command.reservation_id)
        reservation.release()
        repository.add(reservation)


class PaymentCommandHandler(CommandHandler, part_of=Payment):
    """Handles the commands the saga sends to Payment."""

    @handle(RequestPayment)
    def request_payment(self, command: RequestPayment) -> None:
        repository = current_domain.repository_for(Payment)
        try:
            payment = repository.get(command.order_id)
        except ObjectNotFoundError:
            payment = Payment.charge(command.order_id, command.amount)
        else:
            payment.report_outcome()
        repository.add(payment)


class ShippingCommandHandler(CommandHandler, part_of=Shipping):
    """Handles the commands the saga sends to Shipping."""

    @handle(CreateShipment)
    def create_shipment(self, command: CreateShipment) -> None:
        repository = current_domain.repository_for(Shipping)
        try:
            shipment = repository.get(command.order_id)
        except ObjectNotFoundError:
            shipment = Shipping.dispatch(command.order_id)
        else:
            shipment.report_dispatched()
        repository.add(shipment)


class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=[
        "ecommerce::order",
        "ecommerce::inventory",
        "ecommerce::payment",
        "ecommerce::shipping",
    ],
):
    """Coordinates order fulfillment across Order, Inventory, Payment and Shipping."""

    order_id: Identifier()
    reservation_id: Identifier()
    total: Decimal(precision=19, scale=4)
    status: String(default="new")

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        if self.status != "new":
            return
        self.order_id = event.order_id
        self.total = event.total
        self.status = "reserving_stock"
        current_domain.process(CreateReservation(order_id=event.order_id))

    @handle(StockReserved, correlate="order_id")
    def on_stock_reserved(self, event: StockReserved) -> None:
        if self.status != "reserving_stock":
            return
        self.reservation_id = event.reservation_id
        self.status = "awaiting_payment"
        current_domain.process(
            RequestPayment(order_id=self.order_id, amount=self.total)
        )

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        if self.status != "awaiting_payment":
            return
        self.status = "shipping"
        current_domain.process(CreateShipment(order_id=self.order_id))

    @handle(ShipmentDispatched, correlate="order_id")
    def on_shipment_dispatched(self, event: ShipmentDispatched) -> None:
        if self.status == "fulfilled":
            return
        self.status = "fulfilled"

    @handle(PaymentFailed, correlate="order_id")
    def on_payment_failed(self, event: PaymentFailed) -> None:
        if self.status == "cancelled":
            return
        self.status = "cancelled"
        # Release by the order id, which is the reservation's identity. An early
        # PaymentFailed arrives before on_stock_reserved stores reservation_id.
        current_domain.process(CancelReservation(reservation_id=self.order_id))
        current_domain.process(CancelOrder(order_id=self.order_id))


domain.init()
