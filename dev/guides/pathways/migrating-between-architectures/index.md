# Migrating Between Architectures

You can **add commands to a domain that uses application services**, and you can **event-source an aggregate that stores its current state**, one aggregate at a time.

Each change keeps the rest of the domain working. Adding commands adds code. Event-sourcing an aggregate rewrites its methods and its repository.

______________________________________________________________________

## Add commands to a domain that uses application services

The main change is to send a state change as a command through `domain.process()`. You also add read-optimized projections.

### Step 1: Extract commands from application service methods

**Before (application service):** Application services receive raw data and orchestrate directly.

```
from fastapi import FastAPI

from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Entity,
    current_domain,
    use_case,
)
from protean.fields import Float, HasMany, Identifier, Integer, String
from protean.integrations.fastapi import DomainContextMiddleware

domain = Domain(name="Shop")


class OrderItem(Entity, part_of="Order"):
    product_id = Identifier(required=True)
    quantity = Integer(min_value=1, default=1)


class Order(Aggregate):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()
    items = HasMany(OrderItem)

    def add_item(self, product_id, quantity=1):
        self.add_items(OrderItem(product_id=product_id, quantity=quantity))


class OrderService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id, items, total):
        order = Order(customer_id=customer_id, total=total)
        for item in items:
            order.add_item(**item)
        current_domain.repository_for(Order).add(order)
        return order
```

**After (command and handler):** Define an explicit command and move the logic to a command handler.

```
# 1. Define the command
class PlaceOrder(Command, part_of=Order):
    customer_id = Identifier(required=True)
    items = List(required=True)
    total = Float(required=True)


# 2. Create a command handler
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(
            customer_id=command.customer_id,
            total=command.total,
        )
        for item in command.items:
            order.add_item(**item)
        order.place()
        current_domain.repository_for(Order).add(order)
```

### Step 2: Route through domain.process()

**Before:** Calling the application service directly from your endpoint.

```
app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


@app.post("/orders")
async def create_order(payload: dict):
    service = OrderService()
    order = service.place_order(**payload)
    return {"id": order.id}
```

**After:** Build a command and hand it to the domain.

```
app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


@app.post("/orders", status_code=201)
async def create_order(payload: dict):
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}
```

Note

When the command is handled synchronously (`asynchronous=False`, or `command_processing = "sync"` in the domain config), `process()` returns the command handler's return value, so an endpoint can return the created ID. When the engine handles the command later, the return value does not reach the caller. See [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md) for both modes.

### Step 3: Add events for side effects

Move cross-aggregate coordination from service methods to domain events. The command handler in Step 1 calls `order.place()`, which raises `OrderPlaced`:

```
# fragment
# On the aggregate
class Order(Aggregate):
    # ... fields ...

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                total=self.total,
                item_count=len(self.items),
            )
        )


# React in a separate handler
class InventoryHandler(EventHandler, part_of=Inventory):
    @handle(OrderPlaced)
    def reserve_stock(self, event: OrderPlaced):
        # Update inventory in its own transaction
        ...
```

### Step 4: Add projections for reads

Replace direct aggregate queries with purpose-built projections.

```
class OrderPlaced(Event, part_of=Order):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    total = Float()
    item_count = Integer()


# Define a read model
class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    customer_id = Identifier()
    total = Float()
    status = String()
    item_count = Integer()


# Populate it with a projector
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced):
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(
                order_id=event.order_id,
                customer_id=event.customer_id,
                total=event.total,
                status="placed",
                item_count=event.item_count,
            )
        )
```

### Migration checklist

- [ ] Identify application service methods that change state
- [ ] Create a command for each state-changing method
- [ ] Create command handlers (one per aggregate)
- [ ] Update endpoints to use `domain.process()`
- [ ] Move cross-aggregate side effects to event handlers
- [ ] Add projections for read-heavy queries
- [ ] Remove application service methods that no endpoint calls any more
- [ ] Run tests at each step to verify behavior is preserved

______________________________________________________________________

## Event-source an aggregate

The core shift: instead of persisting aggregate state directly, persist the events that produce that state. The aggregate reconstructs itself by replaying events.

### Step 1: Mark the aggregate as event-sourced

```
from protean import Aggregate, Domain
from protean.fields import Float, Identifier, String

domain = Domain(name="Shop")

# Before (CQRS)
class Order(Aggregate):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()



# After (Event Sourcing)
class Order(Aggregate, event_sourced=True):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()
```

### Step 2: Add @apply methods

Event-sourced aggregates must define `@apply` methods that reconstruct state from events. These are the **only** place where state changes happen.

```
class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    total = Float(required=True)


class Order(Aggregate, event_sourced=True):
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float()

    @classmethod
    def place(cls, order_id, customer_id, total):
        order = cls._create_new(id=order_id)
        order.raise_(
            OrderPlaced(
                order_id=order.id,
                customer_id=customer_id,
                total=total,
            )
        )
        return order

    @apply
    def on_placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_id = event.customer_id
        self.total = event.total
        self.status = "placed"
```

The pattern is: **command method raises an event, `@apply` method mutates state**. Because only the `@apply` method changes state, replaying events from the store produces the same aggregate state.

`place()` is a class method. `_create_new()` gives the new order its identity and its constant defaults, so the constructor's required-field check does not run before the event. The `@apply` method then sets every field without a constant default, `id` included, because replay starts from a blank aggregate.

### Step 3: Update command handlers

Command handlers for event-sourced aggregates use the same pattern: the repository automatically loads from the event store and saves by appending events.

```
class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    total = Float(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order.place(
            order_id=command.order_id,
            customer_id=command.customer_id,
            total=command.total,
        )
        current_domain.repository_for(Order).add(order)
```

### Step 4: Configure the event store

Add event store configuration to your `domain.toml`:

```
[event_store]
provider = "message_db"
database_uri = "postgresql://message_store@localhost:5433/message_store"
```

### Step 5: Mix patterns per aggregate

You don't have to migrate everything at once. In one domain, some aggregates can store their current state while others are event-sourced. Each aggregate chooses how it stores its state.

```
# This aggregate uses event sourcing (full audit trail needed)
class Account(Aggregate, event_sourced=True): ...


# This aggregate uses regular CQRS (simple CRUD is sufficient)
class CustomerProfile(Aggregate): ...
```

See the [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) guide for criteria on which aggregates benefit from event sourcing.

### Migration checklist

- [ ] Identify aggregates that need audit trails or temporal queries
- [ ] Add `event_sourced=True` to those aggregates
- [ ] Ensure every state mutation goes through `raise_()` + `@apply`
- [ ] Configure the event store in `domain.toml`
- [ ] Verify projections still populate correctly (they consume events, so they should work unchanged)
- [ ] Add temporal query tests where needed (`at_version`, `as_of`)
- [ ] Run the full test suite

______________________________________________________________________

## General advice

**Migrate one aggregate at a time.** Don't try to move your entire domain in one step. Pick the aggregate that benefits most from the change and migrate it. The rest can follow later, or stay where they are.

**Keep tests green at every step.** Each transformation above is small enough to verify independently. Run your tests after each step, not just at the end.

**The tutorials build complete applications.** If you want to see each approach in a complete application context:

- [CQRS Tutorial](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md): 22 chapters building a bookshelf app with commands, command handlers and projections
- [Event Sourcing Tutorial](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/index.md): 22 chapters building a banking app with full event sourcing
