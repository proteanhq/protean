import datetime

# --8<-- [start:existence_guard_imports]
from typing import Any, cast

# --8<-- [end:existence_guard_imports]
from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    Repository,
    handle,
)

# --8<-- [start:upsert_imports]
from protean.exceptions import ObjectNotFoundError

# --8<-- [end:upsert_imports]
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="IdempotentHandlers")


# --8<-- [start:order]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_name: str | None = None
    total: float
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_name: str | None = None
    total: float
    items: list[dict[str, Any]] = field(default_factory=list)
    placed_at: datetime.datetime | None = None


class OrderPaid(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    shipped_at: datetime.datetime | None = None
    tracking_number: str | None = None


# --8<-- [end:order]


# --8<-- [start:set_based]
class OrderStatus(Aggregate):
    order_id: OrderId = auto(identifier=True)
    status: str = "placed"
    shipped_at: datetime.datetime | None = None
    tracking_number: str | None = None


class OrderStatusEventHandler(EventHandler, part_of=Order):
    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderStatus)
        status = repo.get(event.order_id)
        # Setting status to "shipped" is idempotent.
        # Doing it twice produces the same result.
        status.status = "shipped"
        status.shipped_at = event.shipped_at
        status.tracking_number = event.tracking_number
        repo.add(status)


# --8<-- [end:set_based]


# --8<-- [start:order_stats]
class OrderStats(Aggregate):
    stats_id: str = auto(identifier=True)
    order_totals: dict[str, float] = field(default_factory=dict)
    order_count: int = 0
    total_revenue: float = 0.0

    def record_order(self, order_id: str, total: float) -> None:
        # Keyed by order ID: recording the same order twice is a no-op
        self.order_totals = {**self.order_totals, order_id: total}
        # Recalculate from the stored orders instead of adding to a running total
        self.order_count = len(self.order_totals)
        self.total_revenue = sum(self.order_totals.values())


class OrderStatsEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderStats)
        stats = repo.get("all-orders")
        stats.record_order(event.order_id, event.total)
        repo.add(stats)


# --8<-- [end:order_stats]


# --8<-- [start:check_before_act]
class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available_quantity: int = 0
    reserved_for_orders: list[OrderId] = field(default_factory=list)

    def reserve(self, quantity: int, order_id: str) -> None:
        self.available_quantity -= quantity
        self.reserved_for_orders = [*self.reserved_for_orders, order_id]


class InventoryEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def reserve_inventory(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)

        # One reservation per product: an order can list a product twice
        quantities: dict[str, int] = {}
        for item in event.items:
            product_id = item["product_id"]
            quantities[product_id] = quantities.get(product_id, 0) + item["quantity"]

        for product_id, quantity in quantities.items():
            inventory = repo.get(product_id)

            # Check if this event's reservation was already applied
            if event.order_id in inventory.reserved_for_orders:
                continue  # Already processed, skip

            inventory.reserve(quantity=quantity, order_id=event.order_id)
            repo.add(inventory)


# --8<-- [end:check_before_act]


# --8<-- [start:processed_events]
class CustomerLoyalty(Aggregate):
    customer_id: str = auto(identifier=True)
    points: int = 0
    processed_events: list[str] = field(default_factory=list)

    def add_points(self, amount: int) -> None:
        self.points += amount


class LoyaltyEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def award_points(self, event: OrderPlaced):
        repo = current_domain.repository_for(CustomerLoyalty)
        loyalty = repo.get(event.customer_id)

        # Use the event's unique ID for deduplication
        event_id = event._metadata.headers.id
        if event_id in loyalty.processed_events:
            return  # Already processed

        loyalty.add_points(int(event.total))
        loyalty.processed_events.append(event_id)
        repo.add(loyalty)


# --8<-- [end:processed_events]


# --8<-- [start:global_position]
class ProjectionState(Aggregate):
    state_id: str = auto(identifier=True)
    order_count: int = 0
    total_revenue: float = 0.0
    last_processed_position: int = -1

    def apply_order_placed(self, event: OrderPlaced) -> None:
        self.order_count += 1
        self.total_revenue += event.total


class ProjectionStateHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(ProjectionState)
        state = repo.get("order-projection")

        # Use the store-wide global position for deduplication
        event_position = event._metadata.event_store.global_position
        if event_position <= state.last_processed_position:
            return  # Already processed or older

        # Process the event
        state.apply_order_placed(event)
        state.last_processed_position = event_position
        repo.add(state)


# --8<-- [end:global_position]


# --8<-- [start:upsert]
class OrderSummaryProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    total: float | None = None
    placed_at: datetime.datetime | None = None


class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummaryProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderSummaryProjection)

        # Check if the projection already exists
        try:
            existing = repo.get(event.order_id)
        except ObjectNotFoundError:
            existing = None

        if existing:
            # Already created: update instead of insert
            existing.customer_name = event.customer_name
            existing.total = event.total
            existing.placed_at = event.placed_at
            existing.status = "placed"
            repo.add(existing)
        else:
            # First time: create
            projection = OrderSummaryProjection(
                order_id=event.order_id,
                customer_name=event.customer_name,
                status="placed",
                total=event.total,
                placed_at=event.placed_at,
            )
            repo.add(projection)


# --8<-- [end:upsert]


# --8<-- [start:existence_guard]
class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: OrderId
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)
    status: str = "pending"


class ShipmentRepository(Repository, part_of=Shipment):
    def find_by_order_id(self, order_id: str) -> Shipment | None:
        return self.query.filter(order_id=order_id).first


class ShipmentEventHandler(EventHandler, part_of=Order):
    @handle(OrderPaid)
    def create_shipment(self, event: OrderPaid):
        repo = cast(ShipmentRepository, current_domain.repository_for(Shipment))

        # Check if a shipment already exists for this order
        existing = repo.find_by_order_id(event.order_id)
        if existing:
            return  # Shipment already created

        shipment = Shipment(
            order_id=event.order_id,
            customer_id=event.customer_id,
            items=event.items,
            status="pending",
        )
        repo.add(shipment)


# --8<-- [end:existence_guard]


# --8<-- [start:dashboard]
class OrderDashboardProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    total: float | None = None
    placed_at: datetime.datetime | None = None
    shipped_at: datetime.datetime | None = None


class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboardProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboardProjection)
        # Upsert pattern: create or update
        try:
            projection = repo.get(event.order_id)
        except ObjectNotFoundError:
            projection = OrderDashboardProjection(order_id=event.order_id)

        projection.customer_name = event.customer_name
        projection.status = "placed"
        projection.total = event.total
        projection.placed_at = event.placed_at
        repo.add(projection)

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderDashboardProjection)
        try:
            projection = repo.get(event.order_id)
        except ObjectNotFoundError:
            return  # The order was never projected, so there is nothing to ship
        projection.status = "shipped"
        projection.shipped_at = event.shipped_at
        repo.add(projection)


# --8<-- [end:dashboard]


# --8<-- [start:account]
type AccountId = str


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    balance: float = 0.0
    processed_transfers: list[str] = field(default_factory=list)

    def credit(self, amount: float) -> None:
        self.balance += amount


class MoneyDebited(Event, part_of=Account):
    account_id: AccountId
    target_account_id: AccountId
    transfer_id: str
    amount: float


class AccountEventHandler(EventHandler, part_of=Account):
    @handle(MoneyDebited)
    def credit_target(self, event: MoneyDebited):
        repo = current_domain.repository_for(Account)
        target = repo.get(event.target_account_id)

        # Must deduplicate because credit is additive
        if event.transfer_id in target.processed_transfers:
            return

        target.credit(event.amount)
        target.processed_transfers = [*target.processed_transfers, event.transfer_id]
        repo.add(target)


# --8<-- [end:account]

domain.init()
