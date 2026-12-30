# Status Transitions

DDD CQRS ES

Most aggregates are state machines. An Order moves through DRAFT, PLACED, CONFIRMED, SHIPPED, and DELIVERED. A Subscription cycles through TRIAL, ACTIVE, PAUSED, and CANCELLED. The business rules about which transitions are legal often define the most critical behavior in a domain.

Protean enforces these lifecycle rules through a transition map. You declare the map on a field whose annotation is an Enum, or on a `Status` field.

## Declaring transitions with `field()`

Annotate the field with an Enum and pass `transitions` to `field()`. The map sends each state to the states it may move to next:

```
from enum import Enum

from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
        },
    )
```

The field holds Enum members. Every key and every target in the map must be a member of the field's Enum. A string or a member of another Enum raises `IncorrectUsageError` when the class is created. A type checker also reports a map whose states do not match the annotation.

An assignment outside the map raises `ValidationError`:

```
def place_then_ship():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = OrderStatus.PLACED  # OK: DRAFT → PLACED is allowed
    order.status = OrderStatus.SHIPPED  # ValidationError: PLACED → SHIPPED
```

`transitions` fits only an Enum annotation, alone or with `| None`. Any other annotation raises `IncorrectUsageError` when the class is created.

## Defining a Status field

An Enum annotation declares a status field that holds Enum members:

```
from enum import Enum


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Aggregate):
    status: OrderStatus = OrderStatus.DRAFT
```

Without `transitions`, the field accepts only the states of the Enum and enforces no transition rules.

The field function `Status(OrderStatus)` declares a field that holds the member values, such as `"DRAFT"`. It requires the Enum class as its first argument. Without a `transitions` argument, it behaves like `String(choices=OrderStatus)`.

## Adding transitions

Pass a `transitions` dict mapping each state to its allowed next states. In the map of a `Status` field, a key or a target may also be a member value. A member of another Enum raises `IncorrectUsageError` when the class is created:

```
class Order(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
        },
        default=OrderStatus.DRAFT,
    )
    amount: float | None = None
```

The `amount` field is used in the `atomic_change` examples further down.

States **not appearing as keys** in the dict are terminal. The field allows no outgoing transitions from them. In the example above, `DELIVERED` and `CANCELLED` are terminal states. An empty map, `transitions={}`, makes every state terminal: the field accepts its first value and refuses any later move.

## How enforcement works

### Direct mutation

When you assign a new status value, the framework validates the transition immediately:

```
def place_then_ship():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = "PLACED"  # OK: DRAFT → PLACED is allowed
    order.status = "SHIPPED"  # ValidationError: PLACED → SHIPPED is not allowed
```

The error message tells you exactly what's wrong:

```
ValidationError: {'status': ["Invalid status transition from 'PLACED' to 'SHIPPED'. Allowed transitions: CONFIRMED, CANCELLED"]}
```

Attempting to leave a terminal state produces a different message:

```
ValidationError: {'status': ["Invalid status transition from 'DELIVERED'. 'DELIVERED' is a terminal state with no allowed transitions"]}
```

### Same-value assignment (self-transitions)

By default, assigning a status to its current value is **rejected**. It is treated as a transition and must appear in the transition map like any other. This catches re-entry bugs (calling `approve()` on an already-approved item) at the framework level instead of requiring manual guards.

```
def reenter_draft():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = "DRAFT"  # ValidationError: DRAFT is not in DRAFT's target list
```

The error message guides you toward the fix:

```
ValidationError: {'status': ["Re-entry into 'DRAFT' is not allowed. If this operation should be idempotent, add 'DRAFT' to its own target list in transitions"]}
```

To make a transition **idempotent** (e.g., `cancel()` on an already-cancelled order should be a safe no-op for race condition resilience), add the state to its own target list:

```
class Order(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            # CANCELLED is idempotent: re-entry is explicitly allowed
            OrderStatus.CANCELLED: [OrderStatus.CANCELLED],
        },
        default=OrderStatus.DRAFT,
    )
```

Now `order.status = "CANCELLED"` succeeds when the order is already cancelled.

Three categories of same-value behavior

When designing your transition map, classify each state:

1. **Re-entry is a business error** (most common): Don't list the state in its own targets. `approve()` on a published review fails.
1. **Idempotent by design**: List the state in its own targets. `cancel()` on a cancelled order succeeds as a no-op.
1. **Terminal state**: Omit it from the map entirely. No transitions (including self-transitions) are allowed.

### Initialization

Setting the initial value (from `None`) is always allowed, regardless of the transition map:

```
def create_orders():
    draft = Order()  # status = OrderStatus.DRAFT (via default): OK
    placed = Order(status="PLACED")  # Also OK: initial assignment
    return draft, placed
```

## Working with `atomic_change`

When using `atomic_change` to batch multiple mutations, the framework captures status snapshots on entry and validates the **start-to-end** transition on exit. The check covers the `Status` fields of the aggregate and of its child entities, including a child linked or removed inside the block. Intermediate states are not checked:

```
from protean import atomic_change


def place_with_amount():
    order = Order()  # status = OrderStatus.DRAFT

    with atomic_change(order):
        order.status = "PLACED"
        order.amount = 100.0
    # On exit: validates DRAFT → PLACED: OK

    return order
```

If the overall transition is invalid:

```
def place_and_confirm(order):
    with atomic_change(order):
        order.status = "PLACED"  # DRAFT → PLACED (valid step)
        order.status = "CONFIRMED"  # PLACED → CONFIRMED (valid step)
    # On exit: validates DRAFT → CONFIRMED: not in DRAFT's allowed list → ValidationError
```

## Event-sourced aggregates

For event-sourced aggregates, `raise_()` wraps the `@apply` handler in `atomic_change`. The same start-to-end validation applies:

```
class OrderPlaced(Event, part_of="Order"):
    order_id: str


class Order(Aggregate, event_sourced=True):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
        default=OrderStatus.DRAFT,
    )

    def place(self):
        self.raise_(OrderPlaced(order_id=self.id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.id = event.order_id
        self.status = "PLACED"  # Validated on atomic_change exit
```

**Event replay** (`from_events()`) does **not** validate transitions. Replayed events are historical facts, the framework trusts them. An aggregate from `_create_new()` starts with the field's default, so its creation event can set only the default or a state the default can move to. After the last event, a replay checks the aggregate's fields and post-invariants once.

## Programmatic checking

Use `can_transition_to()` to check whether a transition would be valid without actually performing it. For an order in `DRAFT`:

```
def show_moves(order):
    print(order.can_transition_to("status", OrderStatus.SHIPPED))  # False
    print(order.can_transition_to("status", OrderStatus.PLACED))  # True
```

The method raises `IncorrectUsageError` when the field name is not a field of the class, such as a misspelled `"statsu"`.

This is useful for:

- Aggregate methods that want to check before raising an event
- API responses showing available actions to the client
- Conditional logic in command handlers

## Projections and process managers

A projection or a process manager enforces its transition map on every assignment after it is built. Two paths skip the check:

- A repository load restores the stored state as it is.
- A process manager rebuilt from its transition events takes the recorded state as it is.

## Elements that refuse a transition map

Commands, events, queries and value objects never change after they are built. A transition map on one of their fields raises `IncorrectUsageError` when the class is created.

## Multiple status fields

An aggregate can have multiple independent `Status` fields. Each validates its transitions independently:

```
from enum import Enum


class PaymentStatus(Enum):
    PENDING = "PENDING"
    PAID = "PAID"
    REFUNDED = "REFUNDED"


class FulfillmentStatus(Enum):
    UNFULFILLED = "UNFULFILLED"
    FULFILLED = "FULFILLED"
    RETURNED = "RETURNED"


class Order(Aggregate):
    payment: PaymentStatus = field(
        transitions={
            PaymentStatus.PENDING: [PaymentStatus.PAID],
            PaymentStatus.PAID: [PaymentStatus.REFUNDED],
        },
        default=PaymentStatus.PENDING,
    )
    fulfillment: FulfillmentStatus = field(
        transitions={
            FulfillmentStatus.UNFULFILLED: [FulfillmentStatus.FULFILLED],
            FulfillmentStatus.FULFILLED: [FulfillmentStatus.RETURNED],
        },
        default=FulfillmentStatus.UNFULFILLED,
    )
```

## Best practices

1. **Design the Enum first**: The Enum defines all possible states. Name values clearly. They appear in error messages and database records.
1. **Keep transition maps in the aggregate**: The transition map is business logic. The transition map belongs in the aggregate, with the other business rules.
1. **Use terminal states intentionally**: Terminal states are states with no outgoing transitions (absent from the map's keys). Design them as deliberate end-of-lifecycle markers.
1. **Think about idempotency for every state**: For each state, decide whether re-entry is an error or a deliberate no-op. If a `cancel()` operation should be safe to call twice (e.g., for race conditions), add the state to its own target list: `CANCELLED: [CANCELLED]`.
1. **Combine with invariants**: `Status` enforces *which* transitions are legal. Use `@invariant.pre` for *under what conditions*, for example, "can only confirm an order if payment has been received."

______________________________________________________________________

See also

**Reference:** [Status field](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#status): Field options and argument details.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that complement transition enforcement.
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): The `__setattr__` mechanism that triggers validation.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How `raise_()` and `@apply` interact with `atomic_change`.
