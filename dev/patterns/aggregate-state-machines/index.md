# Model Aggregate Lifecycle as a State Machine

## The Problem

A developer adds a `status` field to an `Order` aggregate and scatters transition logic across multiple command handlers:

```
# fragment
from __future__ import annotations

from protean.fields import Auto, Float, Identifier, String

from protean import handle
from protean import current_domain
from protean import Aggregate, CommandHandler


class Order(Aggregate):
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    status = String(default="draft")
    total = Float(default=0.0)


class OrderCommandHandler(CommandHandler, part_of=Order):

    @handle(PayOrder)
    def pay_order(self, command: PayOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "paid"
        repo.add(order)

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "shipped"
        order.tracking_number = command.tracking_number
        repo.add(order)

    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.status = "cancelled"
        repo.add(order)
```

It compiles. It passes the happy-path tests. Then things go wrong:

- **A cancelled order gets shipped**: Nothing prevents calling `ship_order` on an order whose status is `"cancelled"`. The handler blindly sets `status = "shipped"` regardless of the current state.
- **Valid states are implicit**: Is `"refund_requested"` a valid status? What about `"PAID"` or `"Shipped"`? Only the developer knows the set of allowed states. The code records it only as the strings that appear in handler code.
- **Transitions are invisible**: Which states can transition to which? Can a `"delivered"` order be cancelled? The only way to answer is to read every handler, every event handler, and every batch job that touches the `status` field.
- **Invalid transitions are silent**: Setting `order.status = "shipped"` when the order is in `"draft"` produces no error, no log, no event. The aggregate accepts any string. Downstream consumers then see state sequences that cannot happen in the business.
- **New team members guess**: A developer who joined last month adds a new handler that sets `status = "processing"`, a state that no consumer knows about. Nothing in the codebase prevents it.

The root cause: **the aggregate has a lifecycle, but the lifecycle is encoded as ad-hoc string assignments scattered across the codebase instead of being modeled as an explicit, enforced state machine**.

______________________________________________________________________

## The Pattern

Model the aggregate's lifecycle as an **explicit state machine** with three components:

1. **A closed set of states**: An enum or choices list that defines every valid status value. No other values are possible.
1. **Named transition methods**: Each method represents one valid transition (e.g., `place()`, `ship()`, `cancel()`). The method name comes from the ubiquitous language.
1. **Pre-transition guards**: Each method checks that the aggregate is in a valid source state before performing the transition. Invalid transitions raise an error immediately.

```
States:       draft → placed → paid → shipped → delivered
                 ↓       ↓       ↓
              cancelled  cancelled  refunded

Transitions:
  place()     draft    → placed       (guard: must be draft)
  pay()       placed   → paid         (guard: must be placed)
  ship()      paid     → shipped      (guard: must be paid)
  deliver()   shipped  → delivered    (guard: must be shipped)
  cancel()    draft/placed → cancelled (guard: must be draft or placed)
  refund()    paid     → refunded     (guard: must be paid)
```

The aggregate becomes its own state machine. The set of valid states is visible in one place. The set of valid transitions is visible in the method signatures and their guards. The transition method raises an error the moment code attempts an invalid transition. A consumer downstream never has to detect the impossible state sequence.

______________________________________________________________________

## Applying the Pattern

### Step 1: Define a closed set of states

Use `String(choices=...)` to restrict the status field to a known set of values. Protean rejects any value not in the list at the field level.

```
from enum import Enum


class OrderStatus(Enum):
    DRAFT = "draft"
    PLACED = "placed"
    PAID = "paid"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
```

Using an enum makes the valid states discoverable, importable, and usable in tests and consumers.

### Step 2: Build the aggregate with guarded transition methods

Each lifecycle transition is a named method. The method validates the current state, performs the transition, and raises a domain event.

```
# fragment
from datetime import UTC, datetime

from protean import Aggregate, Command, CommandHandler, Domain, Event
from protean.exceptions import ValidationError
from protean.fields import Auto, DateTime, Float, Identifier, String

domain = Domain(name="OrderStateMachine")


class OrderPlaced(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    total = Float()


class OrderPaid(Event, part_of="Order"):
    order_id = Identifier(required=True)
    customer_id = Identifier(required=True)
    total = Float()


class OrderShipped(Event, part_of="Order"):
    order_id = Identifier(required=True)
    tracking_number = String()


class OrderDelivered(Event, part_of="Order"):
    order_id = Identifier(required=True)
    delivered_at = DateTime()


class OrderCancelled(Event, part_of="Order"):
    order_id = Identifier(required=True)
    reason = String()


class OrderRefunded(Event, part_of="Order"):
    order_id = Identifier(required=True)
    refund_amount = Float()


class Order(Aggregate):
    status = String(
        choices=OrderStatus,
        default=OrderStatus.DRAFT.value,
    )
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    total = Float(default=0.0)
    tracking_number = String()
    shipped_at = DateTime()
    delivered_at = DateTime()
    cancelled_at = DateTime()
    cancellation_reason = String()
    refunded_at = DateTime()

    # --- Transition: draft → placed ---

    def place(self) -> None:
        """Place this order, moving it from draft to placed."""
        if self.status != OrderStatus.DRAFT.value:
            raise ValidationError(
                {"status": [f"Cannot place an order in '{self.status}' status"]}
            )

        self.status = OrderStatus.PLACED.value

        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total=self.total,
            )
        )

    # --- Transition: placed → paid ---

    def pay(self) -> None:
        """Record payment, moving the order from placed to paid."""
        if self.status != OrderStatus.PLACED.value:
            raise ValidationError(
                {"status": [f"Cannot pay an order in '{self.status}' status"]}
            )

        self.status = OrderStatus.PAID.value

        self.raise_(
            OrderPaid(
                order_id=self.order_id,
                customer_id=self.customer_id,
                total=self.total,
            )
        )

    # --- Transition: paid → shipped ---

    def ship(self, tracking_number: str) -> None:
        """Ship this order with the given tracking number."""
        if self.status != OrderStatus.PAID.value:
            raise ValidationError(
                {"status": [f"Cannot ship an order in '{self.status}' status"]}
            )

        self.status = OrderStatus.SHIPPED.value
        self.tracking_number = tracking_number
        self.shipped_at = datetime.now(UTC)

        self.raise_(
            OrderShipped(
                order_id=self.order_id,
                tracking_number=tracking_number,
            )
        )

    # --- Transition: shipped → delivered ---

    def deliver(self) -> None:
        """Mark this order as delivered."""
        if self.status != OrderStatus.SHIPPED.value:
            raise ValidationError(
                {"status": [f"Cannot deliver an order in '{self.status}' status"]}
            )

        self.status = OrderStatus.DELIVERED.value
        self.delivered_at = datetime.now(UTC)

        self.raise_(
            OrderDelivered(
                order_id=self.order_id,
                delivered_at=self.delivered_at,
            )
        )

    # --- Transition: draft|placed → cancelled ---

    def cancel(self, reason: str) -> None:
        """Cancel this order. Only draft or placed orders can be cancelled."""
        allowed = {OrderStatus.DRAFT.value, OrderStatus.PLACED.value}
        if self.status not in allowed:
            raise ValidationError(
                {
                    "status": [
                        (
                            f"Cannot cancel an order in '{self.status}' status; "
                            "only draft or placed orders can be cancelled"
                        )
                    ]
                }
            )

        self.status = OrderStatus.CANCELLED.value
        self.cancelled_at = datetime.now(UTC)
        self.cancellation_reason = reason

        self.raise_(
            OrderCancelled(
                order_id=self.order_id,
                reason=reason,
            )
        )

    # --- Transition: paid → refunded ---

    def refund(self) -> None:
        """Refund this order. Only paid orders can be refunded."""
        if self.status != OrderStatus.PAID.value:
            raise ValidationError(
                {"status": [f"Cannot refund an order in '{self.status}' status"]}
            )

        self.status = OrderStatus.REFUNDED.value
        self.refunded_at = datetime.now(UTC)

        self.raise_(
            OrderRefunded(
                order_id=self.order_id,
                refund_amount=self.total,
            )
        )
```

Guard placement

Each transition method checks its precondition with an early `if` guard in its own body. This is the simplest and most readable approach. Protean's `@invariant.pre` decorator is an alternative that runs before every mutation, useful as a safety net but less precise for per-method guards.

### Step 3: Keep handlers thin

With the state machine inside the aggregate, handlers become orchestrators:

```
# fragment
from protean import current_domain, handle


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier(required=True)


class ShipOrder(Command, part_of=Order):
    order_id = Identifier(required=True)
    tracking_number = String(required=True)


class CancelOrder(Command, part_of=Order):
    order_id = Identifier(required=True)
    reason = String()


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.place()
        repo.add(order)

    @handle(ShipOrder)
    def ship_order(self, command: ShipOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.ship(command.tracking_number)
        repo.add(order)

    @handle(CancelOrder)
    def cancel_order(self, command: CancelOrder):
        repo = current_domain.repository_for(Order)
        order = repo.get(command.order_id)
        order.cancel(command.reason)
        repo.add(order)
```

Every handler follows the same three-line pattern: load, call, save. The aggregate guards its own transitions.

### Step 4: Test the state machine directly

Because the aggregate holds the lifecycle rules, you can test them with plain calls and no infrastructure:

```
import pytest


class TestOrderStateMachine:
    def test_place_draft_order(self, test_domain):
        order = Order(customer_id="cust-1", total=99.99)

        order.place()

        assert order.status == OrderStatus.PLACED.value
        assert len(order._events) == 1
        assert isinstance(order._events[0], OrderPlaced)

    def test_cannot_place_already_placed_order(self, test_domain):
        order = Order(customer_id="cust-1", status=OrderStatus.PLACED.value)

        with pytest.raises(ValidationError) as exc:
            order.place()

        assert "Cannot place an order in 'placed' status" in str(exc.value)

    def test_full_happy_path(self, test_domain):
        order = Order(customer_id="cust-1", total=49.99)

        order.place()
        assert order.status == OrderStatus.PLACED.value

        order.pay()
        assert order.status == OrderStatus.PAID.value

        order.ship(tracking_number="TRK-001")
        assert order.status == OrderStatus.SHIPPED.value

        order.deliver()
        assert order.status == OrderStatus.DELIVERED.value

    def test_cannot_ship_cancelled_order(self, test_domain):
        order = Order(customer_id="cust-1", status=OrderStatus.PLACED.value)
        order.cancel(reason="Customer changed mind")

        with pytest.raises(ValidationError) as exc:
            order.ship(tracking_number="TRK-001")

        assert "Cannot ship an order in 'cancelled' status" in str(exc.value)

    def test_cancel_not_allowed_after_shipping(self, test_domain):
        order = Order(customer_id="cust-1", status=OrderStatus.SHIPPED.value)

        with pytest.raises(ValidationError) as exc:
            order.cancel(reason="Too late")

        assert "only draft or placed orders can be cancelled" in str(exc.value)
```

Each test verifies a specific transition rule. The state machine's behavior is fully documented by the test names.

______________________________________________________________________

### Visualizing the state machine

For complex lifecycles, a transition map makes the state machine scannable at a glance:

```
from typing import ClassVar


class Order(Aggregate):
    """
    State machine:

        draft ──place()──→ placed ──pay()──→ paid ──ship()──→ shipped ──deliver()──→ delivered
          │                   │                │
          └──cancel()──→ cancelled        refund()──→ refunded
                              │
                              └──cancel()──→ cancelled
    """

    # Transition map: source_state → {method_name: target_state}
    TRANSITIONS: ClassVar[dict[str, dict[str, str]]] = {
        "draft": {"place": "placed", "cancel": "cancelled"},
        "placed": {"pay": "paid", "cancel": "cancelled"},
        "paid": {"ship": "shipped", "refund": "refunded"},
        "shipped": {"deliver": "delivered"},
        "delivered": {},
        "cancelled": {},
        "refunded": {},
    }
```

Use the `Status` field for automatic enforcement

Protean's `Status` field can enforce transitions automatically, no manual guards required. The `Status` field uses a simpler format (`state → [allowed_targets]`) rather than the method-mapped dict above. See the [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md) guide for details.

Idempotent transitions

Some operations should be safe to call twice, e.g., `cancel()` on an already-cancelled order. With `Status` field transitions, add the state to its own target list (`OrderStatus.CANCELLED: [OrderStatus.CANCELLED]`). Without `Status` transitions, add an explicit early return in the method guard.

______________________________________________________________________

### Using `@invariant.pre` and `@invariant.post` as safety nets

For aggregates where you want a belt-and-suspenders approach, add invariants that run on every mutation to catch anything that slips through:

```
from typing import ClassVar

from protean import invariant
from protean.exceptions import ValidationError
from protean.fields import Auto, DateTime, Identifier, String


class Order(Aggregate):
    order_id = Auto(identifier=True)
    customer_id = Identifier(required=True)
    status = String(choices=OrderStatus, default=OrderStatus.DRAFT.value)
    tracking_number = String()
    shipped_at = DateTime()

    TERMINAL_STATES: ClassVar[set[str]] = {
        OrderStatus.DELIVERED.value,
        OrderStatus.CANCELLED.value,
        OrderStatus.REFUNDED.value,
    }

    @invariant.pre
    def cannot_modify_terminal_order(self):
        """Safety net: no mutations allowed on orders in terminal states."""
        if self.status in self.TERMINAL_STATES:
            raise ValidationError(
                {"status": [f"Order in '{self.status}' status cannot be modified"]}
            )

    @invariant.post
    def shipped_order_must_have_tracking(self):
        """A shipped order must always have a tracking number."""
        if self.status == OrderStatus.SHIPPED.value and not self.tracking_number:
            raise ValidationError(
                {"tracking_number": ["Shipped orders must have a tracking number"]}
            )

    @invariant.post
    def shipped_order_must_have_timestamp(self):
        """A shipped order must always have a shipped_at timestamp."""
        if self.status == OrderStatus.SHIPPED.value and not self.shipped_at:
            raise ValidationError(
                {"shipped_at": ["Shipped orders must have a shipped_at timestamp"]}
            )
```

The pre-invariant blocks any change to an order in a terminal state. The post-invariants check that a shipped order has a tracking number and a `shipped_at` time. Add a post-invariant like these for each state that needs its own data.

Pre vs post invariants for state machines

`@invariant.pre` runs **before** state changes and is ideal for blocking invalid transitions. `@invariant.post` runs **after** state changes and is better for validating that the resulting state is consistent (e.g., "a shipped order must have a tracking number"). Use both together for comprehensive protection.

______________________________________________________________________

## Anti-Patterns

### Bare string assignments without guards

```
# fragment
# Anti-pattern: no guard, any transition is allowed
def ship(self, tracking_number: str) -> None:
    self.status = "shipped"  # Works even if status is "cancelled"
    self.tracking_number = tracking_number
```

Without a guard, the method silently permits impossible transitions.

**Fix:** Add a guard at the top of every transition method:

```
# fragment
def ship(self, tracking_number: str) -> None:
    if self.status != OrderStatus.PAID.value:
        raise ValidationError(
            {"status": [f"Cannot ship an order in '{self.status}' status"]}
        )
    self.status = OrderStatus.SHIPPED.value
    self.tracking_number = tracking_number
```

### Open-ended status field

```
# fragment
# Anti-pattern: status accepts any string
class Order(Aggregate):
    status = String(default="draft")  # No choices constraint
```

Without `choices`, the field accepts `"shiped"` (typo), `"DRAFT"` (wrong case), or `"pending_review"` (invented state). Use an enum:

```
class Order(Aggregate):
    status = String(
        choices=OrderStatus,
        default=OrderStatus.DRAFT.value,
    )
```

### Generic `update_status` method

```
# fragment
# Anti-pattern: one method for all transitions
def update_status(self, new_status: str) -> None:
    self.status = new_status
```

The `update_status` method is a plain setter under another name. It has no guards, raises no events, and loses the ubiquitous language. "Ship an order" becomes `order.update_status("shipped")` instead of `order.ship()`.

Each transition has different preconditions, different side effects, and different events. They deserve separate methods.

### Transition logic in handlers

```
# fragment
# Anti-pattern: handler knows the state machine
@handle(ShipOrder)
def ship_order(self, command: ShipOrder):
    repo = current_domain.repository_for(Order)
    order = repo.get(command.order_id)

    if order.status != "paid":
        raise ValidationError({"status": ["Only paid orders can be shipped"]})

    order.status = "shipped"
    order.tracking_number = command.tracking_number
    order.shipped_at = datetime.now(timezone.utc)

    order.raise_(OrderShipped(
        order_id=order.order_id,
        tracking_number=command.tracking_number,
    ))

    repo.add(order)
```

The handler knows which states are valid, performs the transition, and raises the event. If another handler, event handler, or batch job also needs to ship orders, the logic is duplicated. Move the state machine into the aggregate.

### Status checks scattered across consumers

```
# fragment
# Anti-pattern: consumers guard against impossible states
@handle(OrderShipped)
def on_order_shipped(self, event: OrderShipped):
    order = repo.get(event.order_id)

    # Defensive check because the aggregate doesn't guard transitions
    if order.status == "cancelled":
        logger.warning("Shipped event for cancelled order %s", event.order_id)
        return

    # ... process shipment
```

If consumers need to guard against impossible state sequences, the aggregate is not doing its job. When the aggregate enforces its own state machine, consumers can trust the events they receive.

______________________________________________________________________

## Summary

| Aspect                   | Without State Machine                      | With State Machine                      |
| ------------------------ | ------------------------------------------ | --------------------------------------- |
| Valid states             | Implicit, scattered in code                | Explicit enum with `choices`            |
| Valid transitions        | Discovered by reading all handlers         | Visible in method signatures and guards |
| Invalid transitions      | Silent, accepted                           | Immediate `ValidationError`             |
| Transition logic         | Duplicated across handlers                 | Centralized in aggregate methods        |
| Events                   | Manually raised in handlers                | Raised inside transition methods        |
| New developer onboarding | Read every handler to understand lifecycle | Read the aggregate class                |
| Testing                  | Requires handlers + infrastructure         | Direct method calls on aggregate        |
| Adding a new state       | Touch every handler that checks status     | Add enum value + one method             |

An aggregate with a `status` field is a state machine. Make it an explicit one. Define the states as an enum. Define each transition as a named method with a guard. Raise events from the transition. Let the aggregate enforce its own lifecycle.

______________________________________________________________________

Related reading

**Patterns:**

- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Named methods for every state transition.
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Different validation at different layers.

**Guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Pre and post invariants on aggregates.
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): Named methods and state changes.
