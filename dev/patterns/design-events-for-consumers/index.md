# Design Events for Consumers

## The Problem

A developer raises a domain event when an order is placed:

```
# fragment
class OrderPlaced(Event, part_of=Order):
    order_id: str
```

The event carries just the order ID. Downstream, an event handler needs to send a confirmation email:

```
# fragment
class NotificationEventHandler(EventHandler, part_of=Notification):

    @handle(OrderPlaced)
    def send_confirmation(self, event: OrderPlaced):
        # Need customer email, name, items, total...
        # But the event only has order_id.
        repo = current_domain.repository_for(Order)
        order = repo.get(event.order_id)

        # Now send the email using order details
        send_email(
            to=order.customer_email,  # Wait, Order doesn't have email...
            subject=f"Order {order.order_id} confirmed",
            body=format_order_details(order),
        )
```

The handler must load the Order aggregate to get the data it needs. But the Notification handler shouldn't know about the Order aggregate at all, it's in a different bounded context. Now a projector also needs the data:

```
# fragment
class OrderSummaryProjector(Projector, projector_for=OrderSummaryProjection, aggregates=[Order]):

    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # Again, need to load the Order to get details
        repo = current_domain.repository_for(Order)
        order = repo.get(event.order_id)

        projection = OrderSummaryProjection(
            order_id=order.order_id,
            customer_name=order.customer_name,  # Need customer data too
            total=order.total,
            item_count=len(order.items),
        )
        current_domain.repository_for(OrderSummaryProjection).add(projection)
```

Every consumer must load the aggregate. This creates a cascade of problems:

- **Coupling through queries**: Every event consumer depends on the Order aggregate's structure. If Order's fields change, every consumer breaks.
- **Performance degradation**: Each consumer triggers a separate database query to load the same aggregate. With five consumers, a single event causes five aggregate loads.
- **Cross-aggregate data access**: The notification handler needs the customer's email, which lives on the Customer aggregate. Now it needs to load *two* aggregates (Order and Customer) to process one event.
- **Event sourcing incompatibility**: In an event-sourced system, the aggregate's current state may have advanced past the state at the time the event was raised. Loading the current aggregate gives you *today's* data, not the data at event time.
- **Broken in async processing**: When handlers process events asynchronously (as they should), the aggregate may change between the moment it raises the event and the moment the handler runs. The handler loads stale or inconsistent data.

The root cause: **events carry references instead of data, forcing consumers to query back to the source**.

______________________________________________________________________

## The Pattern

Design events to carry **enough context for consumers to act independently**, without querying back to the source aggregate.

```
Thin event (anti-pattern):
  OrderPlaced { order_id }
  → Consumer loads Order to get details
  → Consumer loads Customer to get email
  → Coupled, slow, fragile

Rich event (pattern):
  OrderPlaced { order_id, customer_id, customer_name, customer_email,
                items, total, placed_at }
  → Consumer has everything it needs
  → No queries, no coupling, no fragility
```

This doesn't mean events should contain the entire aggregate. It means events should contain the data that **consumers need to do their job**.

### The Litmus Test

For every event you design, ask:

> "Can every consumer of this event process it without loading any other aggregate?"

If the answer is no, the event is too thin. Add the data that consumers need.

______________________________________________________________________

## Delta Events vs Fact Events

Protean supports two styles of events, and the choice affects how you design event payloads.

### Delta Events: What Changed

Delta events capture **the specific change** that occurred. They carry the data relevant to that particular state transition:

```
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_name: str
    customer_email: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_email: str
    tracking_number: str
    carrier: str
    shipped_at: datetime.datetime


class OrderItemAdded(Event, part_of=Order):
    order_id: OrderId
    product_id: str
    product_name: str
    quantity: int
    unit_price: float
    new_total: float
```

Delta events are **specific and intentional**. Each event type carries exactly the data relevant to that operation. This is the primary style for hand-crafted domain events.

**When to use delta events:**

- When different consumers need different data for different events
- When you want precise, minimal event payloads
- When events represent meaningful business operations with specific data
- When using event sourcing (events are the source of truth)

### Fact Events: Complete State Snapshot

Fact events capture **the aggregate's complete state** after a change. Protean can generate these automatically:

```
class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)


class Order(Aggregate, fact_events=True):
    order_id: str = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
```

With `fact_events=True`, Protean automatically raises an `OrderFactEvent` when a repository saves a change to the order. The fact event contains the aggregate's complete state as a snapshot. [Fact Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events) lists the changes that raise one.

**When to use fact events:**

- When consumers need the aggregate's full state (e.g., projections that mirror the aggregate)
- When you want to avoid hand-crafting event payloads for every state change
- When the projection essentially replicates the aggregate's structure
- For simple CQRS patterns where the read model mirrors the write model

**Trade-offs:**

| Aspect           | Delta Events                | Fact Events                            |
| ---------------- | --------------------------- | -------------------------------------- |
| Payload size     | Small (only what changed)   | Large (full state)                     |
| Semantic meaning | High (named operations)     | Low (generic "changed")                |
| Consumer logic   | Process the specific change | Replace the entire state               |
| Event versioning | Must evolve each event type | Evolves with the aggregate             |
| Event sourcing   | Required                    | Not suitable (no operation semantics)  |
| Protean support  | Hand-crafted                | Auto-generated with `fact_events=True` |

### Combining Both

You can use both delta and fact events on the same aggregate. Raise specific delta events for meaningful operations, and let fact events provide a catch-all for projections:

```
class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_email: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


class Order(Aggregate, fact_events=True):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    customer_email: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0
    placed_at: datetime.datetime | None = None

    def place(self):
        self.status = "placed"
        self.placed_at = datetime.datetime.now(datetime.UTC)
        # Delta event with specific operation semantics
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_email=self.customer_email,
                items=[item.to_dict() for item in self.items],
                total=self.total,
                placed_at=self.placed_at,
            )
        )
        # Fact event is also auto-raised on persistence
```

Consumers that care about the specific operation listen for `OrderPlaced`. Projections that just need the latest state listen for the fact event.

______________________________________________________________________

## Event Payload Design Principles

### 1. Include Identifiers for All Referenced Aggregates

Put the identity of every aggregate that a consumer might need to correlate in the event:

```
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId  # This aggregate
    customer_id: str  # Referenced aggregate
    shipping_address_id: str | None = None  # Referenced aggregate
```

Even if a consumer doesn't need all of them, including identifiers is cheap and enables future consumers without changing the event.

### 2. Carry Enough Context for Consumers to Act Without Querying Back

Think about what each consumer does with this event:

```
# Notification handler needs: customer_email, customer_name, order summary
# Projector needs: order details for the read model
# Loyalty handler needs: customer_id, total (to calculate points)
# Analytics handler needs: items, total, placed_at (for reporting)


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str
    customer_name: str  # For notifications
    customer_email: str  # For notifications
    items: list[Any]  # For projections, analytics
    total: float  # For loyalty, analytics
    placed_at: datetime.datetime  # For analytics, projections
```

### 3. Include Cross-Aggregate Data at Event Time

When the event references data from another aggregate, include a snapshot of that data in the event. Don't force consumers to look it up:

```
class PlaceOrder(Command, part_of="Order"):
    order_id: OrderId
    customer_name: str
    customer_email: str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    status: str = "draft"
    total: float = 0.0

    def place(self, customer_name: str, customer_email: str):
        self.status = "placed"
        # Include customer data in the event -- the handler passes it in
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                customer_name=customer_name,
                customer_email=customer_email,
                items=[item.to_dict() for item in self.items],
                total=self.total,
                placed_at=datetime.datetime.now(datetime.UTC),
            )
        )


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # Command carries the cross-aggregate data
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.place(
            customer_name=command.customer_name,
            customer_email=command.customer_email,
        )
        repo.add(order)
```

The command carries the customer data because the caller (API layer) already has it. The aggregate passes it into the event. No consumer needs to load the Customer aggregate.

### 4. Don't Include Everything

Events should carry enough context, not the entire aggregate. Data that no consumer needs should be omitted:

```
# fragment
# Too much -- includes internal implementation details
class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str
    # Internal detail, no consumer needs this
    internal_processing_flags: dict[str, Any] = field(default_factory=dict)
    # Infrastructure concern
    database_version: int | None = None
    # API concern, not domain
    raw_request_payload: dict[str, Any] = field(default_factory=dict)
```

The rule of thumb: include business data that consumers need, exclude infrastructure details.

### 5. Events Are Immutable Contracts

Once an event is published and consumers depend on it, its fields become a contract. Adding a new field with a default is safe for consumers that read fields by name: they ignore it. Removing or renaming fields is a breaking change. A new field can also move the event's Protobuf field numbers, which the [`field_number_changed` rule](https://docs.proteanhq.com/dev/reference/compatibility/#breaking-change-rules) covers.

Design events with care from the start, because you can evolve an event later but removing a field breaks its consumers.

______________________________________________________________________

## Projection-Driven Event Design

Projections are the most common event consumers. A practical approach to event design is to **work backward from the projection**:

### Step 1: Define the Projection

```
class OrderSummaryProjection(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_name: str | None = None
    status: str | None = None
    item_count: int | None = None
    total: float | None = None
    placed_at: datetime.datetime | None = None
    shipped_at: datetime.datetime | None = None
```

### Step 2: Identify What Data Each Event Must Carry

For the projector to build this projection:

- `OrderPlaced` must carry: order_id, customer_name, items (to count), total, placed_at
- `OrderShipped` must carry: order_id, shipped_at

### Step 3: Design Events to Satisfy the Projection

```
class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_name: str
    items: list[Any]
    total: float
    placed_at: datetime.datetime


class OrderShipped(Event, part_of=Order):
    order_id: OrderId
    shipped_at: datetime.datetime
```

### Step 4: Write the Projector

```
class OrderSummaryProjector(
    Projector,
    projector_for=OrderSummaryProjection,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        # No aggregate loading needed -- event has everything
        projection = OrderSummaryProjection(
            order_id=event.order_id,
            customer_name=event.customer_name,
            status="placed",
            item_count=len(event.items),
            total=event.total,
            placed_at=event.placed_at,
        )
        current_domain.repository_for(OrderSummaryProjection).add(projection)

    @handle(OrderShipped)
    def on_order_shipped(self, event: OrderShipped):
        repo = current_domain.repository_for(OrderSummaryProjection)
        projection = repo.get(event.order_id)
        projection.status = "shipped"
        projection.shipped_at = event.shipped_at
        repo.add(projection)
```

Every projector method works entirely from the event data. No aggregate loading, no cross-boundary queries, no coupling.

______________________________________________________________________

## Handling Cross-Domain Events

When events cross domain boundaries (consumed by another bounded context), the payload design becomes even more critical. The consuming domain should never need to query back to the producing domain.

```
# In the Order domain: event published to the broker
domain = Domain(name="Ordering")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    customer_email: str
    items: list[Any]
    total: float
    currency: str
    placed_at: datetime.datetime
```

```
# In the Fulfillment domain: subscriber consumes the event
domain = Domain(name="Fulfillment")


class Shipment(Aggregate):
    shipment_id: str = auto(identifier=True)
    order_id: str
    customer_id: str
    items: list[Any] = field(default_factory=list)


class CreateShipment(Command, part_of=Shipment):
    order_id: str
    customer_id: str
    items: list[Any] = field(default_factory=list)


class OrderEventsSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict):
        # The subscriber can act entirely from the event data
        # No need to call back to the Order domain
        # Protean publishes the event fields under "data", beside "metadata"
        data = payload["data"]
        current_domain.process(
            CreateShipment(
                order_id=data["order_id"],
                customer_id=data["customer_id"],
                items=data["items"],
            )
        )
```

If the event doesn't carry enough data, the Fulfillment domain must call back to the Order domain's API, creating runtime coupling between domains that should be autonomous.

______________________________________________________________________

## When Thin Events Are Acceptable

### Internal Framework Events

Events used purely for internal framework mechanics (e.g., triggering a projection rebuild) can be thin:

```
# fragment
# Internal trigger -- no external consumers
class OrderProjectionStale(Event, part_of=Order):
    order_id: OrderId
```

### Events with Fact Event Fallback

If you use `fact_events=True` on the aggregate, delta events can be thinner because consumers that need full state can listen for the fact event instead:

```
# fragment
# Thin delta event for specific consumers
class OrderCancelled(Event, part_of=Order):
    order_id: OrderId
    reason: str
    # Consumers that need full order state use the OrderFactEvent instead
```

### Single-Consumer Events

If an event has exactly one consumer and that consumer is in the same bounded context, a thin event with an aggregate lookup is a pragmatic choice. But consider that consumers may be added later.

______________________________________________________________________

## Anti-Patterns

### The "Just Load It" Event

```
# fragment
# Anti-pattern: event that's useless without a query
class OrderPlaced(Event, part_of=Order):
    order_id: str
    # That's it. Every consumer must load the Order aggregate.
```

### The event that carries everything

```
# fragment
# Anti-pattern: event with every field from the aggregate
class OrderPlaced(Event, part_of=Order):
    order_id: str
    customer_id: str
    customer_name: str | None = None
    customer_email: str | None = None
    customer_phone: str | None = None
    customer_address: dict[str, Any] = field(default_factory=dict)
    items: list[Any] = field(default_factory=list)
    item_count: int | None = None         # Derivable from items
    total: float | None = None
    subtotal: float | None = None         # Derivable from items
    tax: float | None = None              # Derivable from total - subtotal
    discount: float | None = None
    coupon_code: str | None = None
    internal_notes: str | None = None     # No consumer needs this
    created_by_admin: bool | None = None  # Internal flag
    # ... 20 more fields
```

Include what consumers need, not everything the aggregate has. Derivable fields (item_count from items, subtotal from items) repeat data that consumers can compute.

### Exposing Internal State

```
# fragment
# Anti-pattern: leaking implementation details
class OrderPlaced(Event, part_of=Order):
    order_id: str
    state_machine_state: str | None = None  # Internal implementation detail
    aggregate_version: int | None = None    # Framework concern
    retry_count: int | None = None          # Infrastructure concern
```

Events are part of your domain's public contract. They should contain business-meaningful data, not implementation details.

______________________________________________________________________

## Summary

| Aspect                | Thin Events                       | Rich Events                      |
| --------------------- | --------------------------------- | -------------------------------- |
| Consumer independence | Low (must query back)             | High (self-contained)            |
| Cross-domain coupling | High (consumers depend on source) | Low (consumers are autonomous)   |
| Performance           | Poor (N queries per event)        | Good (no extra queries)          |
| Event sourcing fit    | Poor (state at event time lost)   | Good (snapshot at event time)    |
| Payload size          | Small                             | Larger                           |
| Design effort         | Low (just the ID)                 | Higher (think about consumers)   |
| Evolution cost        | Low (nothing to change)           | Higher (more fields to maintain) |

Design events so that every consumer can process them independently. Include enough context for consumers to act without querying back to the source aggregate. Work backward from the projection to determine what data each event must carry.

______________________________________________________________________

Related reading

**Concepts:**

- [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md): Domain events and their role in the system.
- [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): Read-optimized views built from events.

**Guides:**

- [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md): Defining events, reading their payload and carrying entity data.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Raising events from aggregates and storing them.
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Building read models with projectors.
