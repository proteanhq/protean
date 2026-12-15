"""Functions that build domains for the IR tests."""

from collections.abc import Callable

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
from protean.fields import HasMany, HasOne
from protean.fields import ValueObject as VOField
from protean.fields.containers import Dict, List
from protean.fields.simple import (
    Boolean,
    Date,
    DateTime,
    Float,
    Identifier,
    Integer,
    Status,
    String,
    Text,
)


def local_fqn(builder: Callable[[], Domain], name: str) -> str:
    """Return the FQN of the class ``name`` that ``builder`` declares in its body."""
    return f"{builder.__module__}.{builder.__qualname__}.<locals>.{name}"


def build_field_test_domain() -> Domain:
    """Build a domain with diverse field types for field extraction tests."""
    domain = Domain(name="FieldTest", root_path=".")

    class Address(ValueObject, domain=domain):
        street = String(max_length=255, required=True)
        city = String(max_length=100, required=True)
        zip_code = String(max_length=10, required=True)

    class Variant(Entity, part_of="Product", domain=domain):
        name = String(max_length=100, required=True)
        sku = String(max_length=50)

    class Product(Aggregate, domain=domain):
        name = String(max_length=200, required=True, sanitize=True)
        description = Text()
        price = Float(min_value=0.0)
        quantity = Integer(min_value=0)
        is_active = Boolean(default=True)
        created_at = DateTime()
        launch_date = Date()
        sku = Identifier(required=True)
        tags = List(content_type=str)
        metadata_field = Dict()
        shipping_address = VOField(Address)
        address_book = Dict(value_type=VOField(Address))
        variants = HasMany(Variant)
        status = String(max_length=20, choices=["ACTIVE", "INACTIVE", "ARCHIVED"])
        score = Float(default=0.0)

    domain.init(traverse=False)
    return domain


def build_extended_field_test_domain() -> Domain:
    """Build a domain with HasOne, Reference, callable defaults, descriptions."""
    domain = Domain(name="ExtFieldTest", root_path=".")

    class FeaturedItem(Entity, part_of="Catalog", domain=domain):
        title = String(max_length=200, required=True)

    class Catalog(Aggregate, domain=domain):
        name = String(max_length=100, required=True, description="Catalog name")
        items_cache = List(content_type=str, default=list)
        featured = HasOne(FeaturedItem)

    domain.init(traverse=False)
    return domain


def build_via_and_min_length_domain() -> Domain:
    """Build a domain with HasOne via and String min_length for extraction tests."""
    domain = Domain(name="ViaMinLenTest", root_path=".")

    class Bio(Entity, part_of="Author", domain=domain):
        content = Text()

    class Book(Entity, part_of="Author", domain=domain):
        title = String(max_length=200, required=True)

    class Author(Aggregate, domain=domain):
        name = String(max_length=100, required=True, min_length=3)
        bio = HasOne(Bio, via="author_id")
        books = HasMany(Book)

    domain.init(traverse=False)
    return domain


def build_cluster_test_domain() -> Domain:
    """Build a domain with aggregate, entity, value object, and invariants."""
    domain = Domain(name="ClusterTest", root_path=".")

    class ShippingAddress(ValueObject, domain=domain):
        """A shipping address value object."""

        street = String(max_length=255, required=True)
        city = String(max_length=100, required=True)

    class LineItem(Entity, part_of="Order", domain=domain):
        product_name = String(max_length=200, required=True)
        quantity = Integer(min_value=1, required=True)
        unit_price = Float(min_value=0.0, required=True)

    class Order(Aggregate, domain=domain):
        """An order aggregate with invariants."""

        customer_name = String(max_length=100, required=True)
        total = Float(min_value=0.0)
        shipping_address = VOField(ShippingAddress)
        items = HasMany(LineItem)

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
        customer_name = String(max_length=100, required=True)

    class CancelOrder(Command, part_of="Order", domain=domain):
        order_id = Identifier(required=True)
        reason = String(max_length=500)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id = Identifier(required=True)
        customer_name = String(required=True)
        total_amount = Float(required=True)

    class OrderCancelled(Event, part_of="Order", domain=domain):
        order_id = Identifier(required=True)
        reason = String()

    class Order(Aggregate, fact_events=True, domain=domain):
        customer_name = String(max_length=100, required=True)
        total = Float(min_value=0.0)

    domain.init(traverse=False)
    return domain


def build_handler_test_domain() -> Domain:
    """Build a domain with command handlers, event handlers, and services."""
    domain = Domain(name="HandlerTest", root_path=".")

    class OpenAccount(Command, part_of="Account", domain=domain):
        holder_name = String(max_length=100, required=True)

    class AccountOpened(Event, part_of="Account", domain=domain):
        account_id = Identifier(required=True)
        holder_name = String(required=True)

    class Account(Aggregate, domain=domain):
        holder_name = String(max_length=100, required=True)
        balance = Float(default=0.0)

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
        customer_name = String(max_length=100, required=True)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id = Identifier(required=True)

    class Order(Aggregate, domain=domain):
        customer_name = String(max_length=100, required=True)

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
        account_id = Identifier(required=True)
        holder_name = String(required=True)

    class DepositMade(Event, part_of="BankAccount", domain=domain):
        account_id = Identifier(required=True)
        amount = Float(required=True)

    class BankAccount(Aggregate, event_sourced=True, domain=domain):
        holder_name = String(max_length=100, required=True)
        balance = Float(default=0.0)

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
        customer_name = String(max_length=100, required=True)
        total = Float(default=0.0)

    class Inventory(Aggregate, domain=domain):
        product_name = String(max_length=100, required=True)
        quantity = Integer(default=0)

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
        order_id = Identifier(required=True)
        total = Float(required=True)

    class FlowPaymentConfirmed(Event, part_of="FlowPayment", domain=domain):
        payment_id = Identifier(required=True)
        order_id = Identifier(required=True)

    class FlowPaymentFailed(Event, part_of="FlowPayment", domain=domain):
        order_id = Identifier(required=True)
        reason = String()

    class FlowOrder(Aggregate, domain=domain):
        total = Float(default=0.0)

    class FlowPayment(Aggregate, domain=domain):
        order_id = Identifier()
        amount = Float()

    class OrderFulfillment(
        ProcessManager,
        stream_categories=["flow_order", "flow_payment"],
        domain=domain,
    ):
        order_id = Identifier()
        status = String(default="new")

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
        account_id = Identifier(required=True)
        holder_name = String(required=True)

    class AccountUpdated(Event, part_of="Account", domain=domain):
        account_id = Identifier(required=True)

    class Account(Aggregate, domain=domain):
        holder_name = String(max_length=100, required=True)

    domain.init(traverse=False)

    AccountCreated.meta_.published = True

    return domain


def build_status_field_domain() -> Domain:
    """Build a domain with Status fields for IR extraction tests."""
    from enum import Enum

    domain = Domain(name="StatusTest", root_path=".")

    class OrderStatus(Enum):
        DRAFT = "DRAFT"
        PLACED = "PLACED"
        CONFIRMED = "CONFIRMED"
        SHIPPED = "SHIPPED"
        CANCELLED = "CANCELLED"

    class Order(Aggregate, domain=domain):
        status = Status(
            OrderStatus,
            default="DRAFT",
            transitions={
                OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
                OrderStatus.PLACED: [OrderStatus.CONFIRMED],
                OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            },
        )
        category = Status(OrderStatus, default="DRAFT")

    domain.init(traverse=False)
    return domain


def build_database_model_domain() -> Domain:
    """Build a domain with database models, Reference fields, and HasMany via."""
    domain = Domain(name="DbModelTest", root_path=".")

    class Order(Entity, part_of="Customer", domain=domain):
        description = String(max_length=200)

    class Customer(Aggregate, domain=domain):
        name = String(max_length=100, required=True)
        orders = HasMany(Order, via="customer_id")

    class CustomerModel(
        DatabaseModel, part_of=Customer, schema_name="customers", domain=domain
    ):
        name = Text()

    class CustomerReportModel(
        DatabaseModel,
        part_of=Customer,
        database_type="elasticsearch",
        schema_name="customer_reports",
        domain=domain,
    ):
        name = Text()

    domain.init(traverse=False)
    return domain


def build_integration_domain() -> Domain:
    """Build a domain that fills every IR section at once."""
    from protean.utils.mixins import read

    domain = Domain(name="Fulfillment", root_path=".")

    class Money(ValueObject, domain=domain):
        amount = Float(default=0.0)
        currency = String(max_length=3, default="USD")

    class LineItem(Entity, part_of="Order", domain=domain):
        product_name = String(max_length=200, required=True)
        quantity = Integer(min_value=1, required=True)
        unit_price = VOField(Money)

    class PlaceOrder(Command, part_of="Order", domain=domain):
        customer_name = String(max_length=100, required=True)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        order_id = Identifier(required=True)
        customer_name = String(required=True)
        total = Float(required=True)

    class OrderShipped(Event, part_of="Order", domain=domain):
        order_id = Identifier(required=True)

    class Order(Aggregate, domain=domain):
        customer_name = String(max_length=100, required=True)
        total = VOField(Money)
        items = HasMany(LineItem)

    class OrderCommandHandler(CommandHandler, part_of=Order, domain=domain):
        @handle(PlaceOrder)
        def handle_place_order(self, command):
            pass

    class StockReserved(Event, part_of="Inventory", domain=domain):
        product_name = String(required=True)
        quantity = Integer(required=True)

    class Inventory(Aggregate, domain=domain):
        product_name = String(max_length=200, required=True)
        stock = Integer(default=0)

    class InventoryReactor(EventHandler, part_of=Inventory, domain=domain):
        """Cross-aggregate handler that reacts to ``OrderPlaced``."""

        @handle(OrderPlaced)
        def on_order_placed(self, event):
            pass

    class CreateShipment(Command, part_of="Shipment", domain=domain):
        order_id = Identifier(required=True)
        address = String(max_length=500, required=True)

    class ShipmentDispatched(Event, part_of="Shipment", domain=domain):
        shipment_id = Identifier(required=True)
        order_id = Identifier(required=True)

    class Shipment(Aggregate, domain=domain):
        order_id = Identifier(required=True)
        address = String(max_length=500)
        dispatched = Boolean(default=False)

    class OrderFulfillment(
        ProcessManager, stream_categories=["order", "shipment"], domain=domain
    ):
        order_id = Identifier()
        status = String(default="new")

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_order_placed(self, event):
            self.order_id = event.order_id
            self.status = "awaiting_shipment"

        @handle(ShipmentDispatched, correlate="order_id", end=True)
        def on_shipment_dispatched(self, event):
            self.status = "fulfilled"

    class OrderDashboard(Projection, domain=domain):
        order_id = Identifier(identifier=True)
        customer_name = String(max_length=100)
        total_amount = Float(default=0.0)
        shipped = Boolean(default=False)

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
        order_id = Identifier(required=True)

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

        street = String(max_length=255, required=True)
        city = String(max_length=100, required=True)

    class LineItem(Entity, part_of="Order", domain=domain):
        """A single item within an order."""

        product_name = String(max_length=200, required=True)
        quantity = Integer(min_value=1, required=True)

    class PlaceOrder(Command, part_of="Order", domain=domain):
        """Request to place a new order."""

        customer_name = String(max_length=100, required=True)

    class OrderPlaced(Event, part_of="Order", domain=domain):
        """Emitted when an order is successfully placed."""

        order_id = Identifier(required=True)

    class Order(Aggregate, domain=domain):
        """An order placed by a customer."""

        customer_name = String(max_length=100, required=True)
        address = VOField(Address)
        items = HasMany(LineItem)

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

        amount = Float(default=0.0)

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

        order_id = Identifier(identifier=True)
        customer_name = String(max_length=100)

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

        order_id = Identifier(required=True)

    class OrderSummaryQueryHandler(QueryHandler, part_of=OrderSummary, domain=domain):
        """Handles order summary queries."""

        @read(GetOrderSummary)
        def by_order(self, query):
            pass

    domain.init(traverse=False)
    return domain
