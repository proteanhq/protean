"""Functions that build domains for the IR tests."""

import datetime
from collections.abc import Callable
from typing import Any

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    Domain,
    DomainService,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    ValueObject,
    handle,
    invariant,
)
from protean.core.aggregate import apply
from protean.fields import auto, field


def local_fqn(builder: Callable[[], Domain], name: str) -> str:
    """Return the FQN of the class ``name`` that ``builder`` declares in its body."""
    return f"{builder.__module__}.{builder.__qualname__}.<locals>.{name}"


def build_field_test_domain() -> Domain:
    """Build a domain with diverse field types for field extraction tests."""
    domain = Domain(name="FieldTest", root_path=".")

    class Address(ValueObject, domain=domain):
        street: str = field(max_length=255)
        city: str = field(max_length=100)
        zip_code: str = field(max_length=10)

    class Variant(Entity, part_of="Product", domain=domain):
        name: str = field(max_length=100)
        sku: str | None = field(max_length=50, default=None)

    class Product(Aggregate, domain=domain):
        name: str = field(max_length=200, sanitize=True)
        description: str | None = None
        price: float | None = field(min_value=0.0, default=None)
        quantity: int | None = field(min_value=0, default=None)
        is_active: bool = True
        created_at: datetime.datetime | None = None
        launch_date: datetime.date | None = None
        sku: str
        tags: list[str] = field(default_factory=list)
        metadata_field: dict[str, Any] | list[Any] = field(default_factory=dict)
        shipping_address: Address | None = None
        address_book: dict[str, Address] = field(default_factory=dict)
        variants: list[Variant] = field(default_factory=list)
        status: str | None = field(
            max_length=20, choices=["ACTIVE", "INACTIVE", "ARCHIVED"], default=None
        )
        score: float = 0.0

    domain.init(traverse=False)
    return domain


def build_extended_field_test_domain() -> Domain:
    """Build a domain with a child entity, an empty list default and a description."""
    domain = Domain(name="ExtFieldTest", root_path=".")

    class FeaturedItem(Entity, part_of="Catalog", domain=domain):
        title: str = field(max_length=200)

    class Catalog(Aggregate, domain=domain):
        name: str = field(max_length=100, description="Catalog name")
        items_cache: list[str] = field(default_factory=list)
        featured: FeaturedItem | None = None

    domain.init(traverse=False)
    return domain


def build_via_and_min_length_domain() -> Domain:
    """Build a domain with ``via`` on a child field and ``min_length`` on a text field."""
    domain = Domain(name="ViaMinLenTest", root_path=".")

    class Bio(Entity, part_of="Author", domain=domain):
        content: str | None = None

    class Book(Entity, part_of="Author", domain=domain):
        title: str = field(max_length=200)

    class Author(Aggregate, domain=domain):
        name: str = field(max_length=100, min_length=3)
        bio: Bio | None = field(via="author_id", default=None)
        books: list[Book] = field(default_factory=list)

    domain.init(traverse=False)
    return domain


def build_cluster_test_domain() -> Domain:
    """Build a domain with aggregate, entity, value object, and invariants."""
    domain = Domain(name="ClusterTest", root_path=".")

    class ShippingAddress(ValueObject, domain=domain):
        """A shipping address value object."""

        street: str = field(max_length=255)
        city: str = field(max_length=100)

    class LineItem(Entity, part_of="Order", domain=domain):
        product_name: str = field(max_length=200)
        quantity: int = field(min_value=1)
        unit_price: float = field(min_value=0.0)

    class Order(Aggregate, domain=domain):
        """An order aggregate with invariants."""

        customer_name: str = field(max_length=100)
        total: float | None = field(min_value=0.0, default=None)
        shipping_address: ShippingAddress | None = None
        items: list[LineItem] = field(default_factory=list)

        @invariant.post
        def total_must_be_positive(self):
            if self.total is not None and self.total < 0:
                raise ValueError("Total must be positive")

    domain.init(traverse=False)
    return domain


def build_command_event_test_domain() -> Domain:
    """Build a domain with commands, events, and fact events."""
    domain = Domain(name="Ordering", root_path=".")

    class PlaceOrder(Command, part_of="Order", domain=domain):
        customer_name: str = field(max_length=100)

    class CancelOrder(Command, part_of="Order", domain=domain):
        order_id: str
        reason: str | None = field(max_length=500, default=None)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id: str
        customer_name: str
        total_amount: float

    class OrderCancelled(Event, part_of="Order", domain=domain):
        order_id: str
        reason: str | None = None

    class Order(Aggregate, fact_events=True, domain=domain):
        customer_name: str = field(max_length=100)
        total: float | None = field(min_value=0.0, default=None)

    domain.init(traverse=False)
    return domain


def build_handler_test_domain() -> Domain:
    """Build a domain with command handlers, event handlers, and services."""
    domain = Domain(name="HandlerTest", root_path=".")

    class OpenAccount(Command, part_of="Account", domain=domain):
        holder_name: str = field(max_length=100)

    class AccountOpened(Event, part_of="Account", domain=domain):
        account_id: str
        holder_name: str

    class Account(Aggregate, domain=domain):
        holder_name: str = field(max_length=100)
        balance: float = 0.0

    class AccountCommandHandler(CommandHandler, part_of=Account, domain=domain):
        @handle(OpenAccount)
        def handle_open_account(self, command):
            pass

    class AccountEventHandler(EventHandler, part_of=Account, domain=domain):
        @handle(AccountOpened)
        def on_account_opened(self, event):
            pass

    class AccountService(ApplicationService, part_of=Account, domain=domain):
        pass

    class AccountRepository(Repository, part_of=Account, domain=domain):
        pass

    domain.init(traverse=False)
    return domain


def build_resilient_handler_test_domain() -> Domain:
    """Build a domain with handlers that declare resilience options."""
    from datetime import timedelta

    domain = Domain(name="ResilientTest", root_path=".")

    class PlaceOrder(Command, part_of="Order", domain=domain):
        customer_name: str = field(max_length=100)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id: str

    class Order(Aggregate, domain=domain):
        customer_name: str = field(max_length=100)

    class OrderCommandHandler(
        CommandHandler,
        part_of=Order,
        timeout=timedelta(minutes=15),
        retries=3,
        backoff="exponential",
        retry_exceptions=[ValueError, "myapp.errors.TransientError"],
        domain=domain,
    ):
        @handle(PlaceOrder)
        def handle_place_order(self, command):
            pass

    class OrderEventHandler(
        EventHandler,
        part_of=Order,
        retries=5,
        backoff="linear",
        retry_exceptions=[RuntimeError],
        domain=domain,
    ):
        @handle(OrderPlaced)
        def on_order_placed(self, event):
            pass

    domain.init(traverse=False)
    return domain


def build_es_aggregate_domain() -> Domain:
    """Build a domain with an event-sourced aggregate and @apply handlers."""
    domain = Domain(name="Banking", root_path=".")

    class AccountOpened(Event, part_of="BankAccount", domain=domain):
        account_id: str
        holder_name: str

    class DepositMade(Event, part_of="BankAccount", domain=domain):
        account_id: str
        amount: float

    class BankAccount(Aggregate, event_sourced=True, domain=domain):
        holder_name: str = field(max_length=100)
        balance: float = 0.0

        @apply
        def opened(self, event: AccountOpened) -> None:
            self.holder_name = event.holder_name

        @apply
        def deposited(self, event: DepositMade) -> None:
            self.balance += event.amount

    domain.init(traverse=False)
    return domain


def build_domain_service_domain() -> Domain:
    """Build a domain with a domain service spanning multiple aggregates."""
    domain = Domain(name="Fulfillment", root_path=".")

    class Order(Aggregate, domain=domain):
        customer_name: str = field(max_length=100)
        total: float = 0.0

    class Inventory(Aggregate, domain=domain):
        product_name: str = field(max_length=100)
        quantity: int = 0

    class PlaceOrderService(DomainService, part_of=[Order, Inventory], domain=domain):
        @invariant.pre
        def inventory_must_have_stock(self):
            pass

    domain.init(traverse=False)
    return domain


def build_process_manager_domain() -> Domain:
    """Build a domain with a process manager with start/end/correlate."""
    domain = Domain(name="OrderFlow", root_path=".")

    class FlowOrderPlaced(Event, part_of="FlowOrder", domain=domain):
        order_id: str
        total: float

    class FlowPaymentConfirmed(Event, part_of="FlowPayment", domain=domain):
        payment_id: str
        order_id: str

    class FlowPaymentFailed(Event, part_of="FlowPayment", domain=domain):
        order_id: str
        reason: str | None = None

    class FlowOrder(Aggregate, domain=domain):
        total: float = 0.0

    class FlowPayment(Aggregate, domain=domain):
        order_id: str | None = None
        amount: float | None = None

    class OrderFulfillment(
        ProcessManager,
        stream_categories=["flow_order", "flow_payment"],
        domain=domain,
    ):
        order_id: str | None = None
        status: str = "new"

        @handle(FlowOrderPlaced, start=True, correlate="order_id")
        def on_order_placed(self, event: FlowOrderPlaced) -> None:
            self.order_id = event.order_id
            self.status = "awaiting_payment"

        @handle(FlowPaymentConfirmed, correlate="order_id")
        def on_payment_confirmed(self, event: FlowPaymentConfirmed) -> None:
            self.status = "completed"
            self.mark_as_complete()

        @handle(FlowPaymentFailed, correlate="order_id", end=True)
        def on_payment_failed(self, event: FlowPaymentFailed) -> None:
            self.status = "cancelled"

    domain.init(traverse=False)
    return domain


def build_published_event_domain() -> Domain:
    """Build a domain with published events for contract testing."""
    domain = Domain(name="PublishedTest", root_path=".")

    class AccountCreated(Event, part_of="Account", domain=domain):
        account_id: str
        holder_name: str

    class AccountUpdated(Event, part_of="Account", domain=domain):
        account_id: str

    class Account(Aggregate, domain=domain):
        holder_name: str = field(max_length=100)

    domain.init(traverse=False)

    AccountCreated.meta_.published = True

    return domain


def build_status_field_domain() -> Domain:
    """Build a domain with ``Enum`` fields, one with ``transitions``."""
    from enum import Enum

    domain = Domain(name="StatusTest", root_path=".")

    class OrderStatus(Enum):
        DRAFT = "DRAFT"
        PLACED = "PLACED"
        CONFIRMED = "CONFIRMED"
        SHIPPED = "SHIPPED"
        CANCELLED = "CANCELLED"

    class Order(Aggregate, domain=domain):
        status: OrderStatus = field(
            default=OrderStatus.DRAFT,
            transitions={
                OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
                OrderStatus.PLACED: [OrderStatus.CONFIRMED],
                OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            },
        )
        category: OrderStatus = OrderStatus.DRAFT

    domain.init(traverse=False)
    return domain


def build_database_model_domain() -> Domain:
    """Build a domain with a database model and ``via`` on a child list."""
    domain = Domain(name="DbModelTest", root_path=".")

    class Order(Entity, part_of="Customer", domain=domain):
        description: str | None = field(max_length=200, default=None)

    class Customer(Aggregate, domain=domain):
        name: str = field(max_length=100)
        orders: list[Order] = field(via="customer_id", default_factory=list)

    class CustomerModel(
        DatabaseModel, part_of=Customer, schema_name="customers", domain=domain
    ):
        name: str | None = None

    class CustomerReportModel(
        DatabaseModel,
        part_of=Customer,
        database_type="elasticsearch",
        schema_name="customer_reports",
        domain=domain,
    ):
        name: str | None = None

    domain.init(traverse=False)
    return domain


def build_integration_domain() -> Domain:
    """Build a domain that fills every IR section at once."""
    from protean.utils.mixins import read

    domain = Domain(name="Fulfillment", root_path=".")

    class Money(ValueObject, domain=domain):
        amount: float = 0.0
        currency: str = field(max_length=3, default="USD")

    class LineItem(Entity, part_of="Order", domain=domain):
        product_name: str = field(max_length=200)
        quantity: int = field(min_value=1)
        unit_price: Money | None = None

    class PlaceOrder(Command, part_of="Order", domain=domain):
        customer_name: str = field(max_length=100)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id: str
        customer_name: str
        total: float

    class OrderShipped(Event, part_of="Order", domain=domain):
        order_id: str

    class Order(Aggregate, domain=domain):
        customer_name: str = field(max_length=100)
        total: Money | None = None
        items: list[LineItem] = field(default_factory=list)

    class OrderCommandHandler(CommandHandler, part_of=Order, domain=domain):
        @handle(PlaceOrder)
        def handle_place_order(self, command):
            pass

    class StockReserved(Event, part_of="Inventory", domain=domain):
        product_name: str
        quantity: int

    class Inventory(Aggregate, domain=domain):
        product_name: str = field(max_length=200)
        stock: int = 0

    class InventoryReactor(EventHandler, part_of=Inventory, domain=domain):
        """Cross-aggregate handler that reacts to ``OrderPlaced``."""

        @handle(OrderPlaced)
        def on_order_placed(self, event):
            pass

    class CreateShipment(Command, part_of="Shipment", domain=domain):
        order_id: str
        address: str = field(max_length=500)

    class ShipmentDispatched(Event, part_of="Shipment", domain=domain):
        shipment_id: str
        order_id: str

    class Shipment(Aggregate, domain=domain):
        order_id: str
        address: str | None = field(max_length=500, default=None)
        dispatched: bool = False

    class OrderFulfillment(
        ProcessManager, stream_categories=["order", "shipment"], domain=domain
    ):
        order_id: str | None = None
        status: str = "new"

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_order_placed(self, event):
            self.order_id = event.order_id
            self.status = "awaiting_shipment"

        @handle(ShipmentDispatched, correlate="order_id", end=True)
        def on_shipment_dispatched(self, event):
            self.status = "fulfilled"

    class OrderDashboard(Projection, domain=domain):
        order_id: str = auto(identifier=True)
        customer_name: str | None = field(max_length=100, default=None)
        total_amount: float = 0.0
        shipped: bool = False

    class OrderDashboardProjector(
        Projector,
        projector_for=OrderDashboard,
        aggregates=[Order],
        domain=domain,
    ):
        @handle(OrderPlaced)
        def on_order_placed(self, event):
            pass

        @handle(OrderShipped)
        def on_order_shipped(self, event):
            pass

    class GetOrderDashboard(Query, part_of=OrderDashboard, domain=domain):
        order_id: str

    class OrderDashboardQueryHandler(
        QueryHandler, part_of=OrderDashboard, domain=domain
    ):
        @read(GetOrderDashboard)
        def by_order(self, query):
            pass

    class ExternalPaymentSubscriber(
        Subscriber,
        broker="default",
        stream="payment_gateway",
        domain=domain,
    ):
        def __call__(self, payload):
            pass

    domain.init(traverse=False)
    return domain


def build_description_test_domain() -> Domain:
    """Build a domain where every element type has a docstring."""
    from protean.utils.mixins import read

    domain = Domain(name="DescriptionTest", root_path=".")

    class Address(ValueObject, domain=domain):
        """A postal address."""

        street: str = field(max_length=255)
        city: str = field(max_length=100)

    class LineItem(Entity, part_of="Order", domain=domain):
        """A single item within an order."""

        product_name: str = field(max_length=200)
        quantity: int = field(min_value=1)

    class PlaceOrder(Command, part_of="Order", domain=domain):
        """Request to place a new order."""

        customer_name: str = field(max_length=100)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        """Emitted when an order is successfully placed."""

        order_id: str

    class Order(Aggregate, domain=domain):
        """An order placed by a customer."""

        customer_name: str = field(max_length=100)
        address: Address | None = None
        items: list[LineItem] = field(default_factory=list)

    class OrderCommandHandler(CommandHandler, part_of=Order, domain=domain):
        """Handles order commands."""

        @handle(PlaceOrder)
        def handle_place(self, command):
            pass

    class OrderEventHandler(EventHandler, part_of=Order, domain=domain):
        """Reacts to order events."""

        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    class OrderService(ApplicationService, part_of=Order, domain=domain):
        """Application service for order use cases."""

    class OrderRepository(Repository, part_of=Order, domain=domain):
        """Custom repository for orders."""

    class Payment(Aggregate, domain=domain):
        """A payment for an order."""

        amount: float = 0.0

    class OrderValidator(DomainService, part_of=[Order, Payment], domain=domain):
        """Validates orders across business rules."""

    class PaymentSubscriber(
        Subscriber, broker="default", stream="ext_payments", domain=domain
    ):
        """Consumes external payment events."""

        def __call__(self, payload):
            pass

    class OrderSummary(Projection, domain=domain):
        """Read-optimized order summary."""

        order_id: str = auto(identifier=True)
        customer_name: str | None = field(max_length=100, default=None)

    class OrderSummaryProjector(
        Projector,
        projector_for=OrderSummary,
        aggregates=[Order],
        domain=domain,
    ):
        """Projects order events into OrderSummary."""

        @handle(OrderPlaced)
        def on_placed(self, event):
            pass

    class GetOrderSummary(Query, part_of=OrderSummary, domain=domain):
        """Query to fetch an order summary."""

        order_id: str

    class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary, domain=domain):
        """Handles order summary queries."""

        @read(GetOrderSummary)
        def by_order(self, query):
            pass

    domain.init(traverse=False)
    return domain
