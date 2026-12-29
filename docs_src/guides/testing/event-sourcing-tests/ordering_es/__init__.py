# --8<-- [start:domain]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    ValueObject,
    apply,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")


class Pricing(ValueObject):
    grand_total: float


class OrderCreated(Event, part_of="Order"):
    order_id: str
    customer: str
    amount: float


class OrderConfirmed(Event, part_of="Order"):
    order_id: str


class PaymentPending(Event, part_of="Order"):
    order_id: str
    payment_id: str


class PaymentFailed(Event, part_of="Order"):
    order_id: str
    payment_id: str


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    customer: str | None = field(max_length=100, default=None)
    pricing: Pricing | None = None
    status: str | None = field(max_length=20, default=None)

    @classmethod
    def create(cls, order_id, customer, amount):
        order = cls._create_new(order_id=order_id)
        order.raise_(OrderCreated(order_id=order_id, customer=customer, amount=amount))
        return order

    def confirm(self):
        self.raise_(OrderConfirmed(order_id=self.order_id))

    def initiate_payment(self, payment_id):
        if self.status != "CONFIRMED":
            raise ValidationError(
                {"status": ["Order must be confirmed before payment"]}
            )
        self.raise_(PaymentPending(order_id=self.order_id, payment_id=payment_id))

    @apply
    def on_created(self, event: OrderCreated):
        self.order_id = event.order_id
        self.customer = event.customer
        self.pricing = Pricing(grand_total=event.amount)
        self.status = "CREATED"

    @apply
    def on_confirmed(self, event: OrderConfirmed):
        self.status = "CONFIRMED"

    @apply
    def on_payment_pending(self, event: PaymentPending):
        self.status = "PAYMENT_PENDING"

    @apply
    def on_payment_failed(self, event: PaymentFailed):
        self.status = "CONFIRMED"


class CreateOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)
    customer: str
    amount: float


class ConfirmOrder(Command, part_of=Order):
    order_id: str = field(identifier=True)


class InitiatePayment(Command, part_of=Order):
    order_id: str = field(identifier=True)
    payment_id: str


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(CreateOrder)
    def create_order(self, command: CreateOrder):
        order = Order.create(command.order_id, command.customer, command.amount)
        current_domain.repository_for(Order).add(order)
        return order.order_id  # the DSL finds the new aggregate by this id

    @handle(ConfirmOrder)
    def confirm_order(self, command: ConfirmOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.confirm()
        repo.add(order)

    @handle(InitiatePayment)
    def initiate_payment(self, command: InitiatePayment):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.initiate_payment(command.payment_id)
        repo.add(order)


# --8<-- [end:domain]


# --8<-- [start:process_manager]
from protean import ProcessManager


class PaymentTracking(ProcessManager, stream_categories=["ordering::order"]):
    order_id: str | None = None
    status: str = "new"

    @handle(OrderConfirmed, start=True, correlate="order_id")
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"

    @handle(PaymentPending, correlate="order_id")
    def on_payment_pending(self, event: PaymentPending) -> None:
        self.status = "payment_pending"

    @handle(PaymentFailed, correlate="order_id", end=True)
    def on_payment_failed(self, event: PaymentFailed) -> None:
        self.status = "failed"


# --8<-- [end:process_manager]


# --8<-- [start:projection]
from protean import Projection, Projector
from protean.core.projector import on


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    customer: str | None = None
    status: str | None = None


class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @on(OrderCreated)
    def on_order_created(self, event: OrderCreated) -> None:
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id, customer=event.customer, status="CREATED"
            )
        )

    @on(OrderConfirmed)
    def on_order_confirmed(self, event: OrderConfirmed) -> None:
        repo = current_domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.status = "CONFIRMED"
        repo.add(summary)


# --8<-- [end:projection]
