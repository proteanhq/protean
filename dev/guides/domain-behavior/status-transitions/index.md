# Status Transitions

DDD CQRS ES

Here is how to declare which states a status field can move between, and how to change the status under that rule. To learn why an aggregate has a lifecycle, see [Aggregates move through a lifecycle](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#aggregates-move-through-a-lifecycle).

## Declare the allowed moves

Define the states as an `Enum`, and annotate the field with it:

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

Pass a `transitions` map to `field()`. It names the states that each state can move to next:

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

Leave a final state out of the map's keys. `DELIVERED` and `CANCELLED` are final here, so the field refuses every move out of them. Write each state in the map as a member of the Enum.

A new order can start in any state, because the first value is not a move:

```
def create_orders():
    draft = Order()  # status = OrderStatus.DRAFT (via default): OK
    placed = Order(status=OrderStatus.PLACED)  # Also OK: initial assignment
    return draft, placed
```

## Change the status

Assign the new state. A move that the map does not list raises `ValidationError`:

```
def place_then_ship():
    order = Order()  # status = OrderStatus.DRAFT
    order.status = OrderStatus.PLACED  # OK: DRAFT → PLACED is allowed
    order.status = OrderStatus.SHIPPED  # ValidationError: PLACED → SHIPPED
```

The error names the moves that are allowed:

```
ValidationError: {'status': ["Invalid status transition from 'PLACED' to 'SHIPPED'. Allowed transitions: CONFIRMED, CANCELLED"]}
```

To require more than a legal move, such as a received payment before `CONFIRMED`, add an [`@invariant.post`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#declare-an-invariant) that raises when the order is `CONFIRMED` and unpaid. A `pre` invariant sees only the state before the move, so it cannot check the new status.

## Allow a state to be set twice

An assignment of the current state is refused by default, outside an [`atomic_change`](#change-the-status-with-other-fields) block:

```
def reenter_draft():
    order = Order()  # status = OrderStatus.DRAFT
    # ValidationError: DRAFT is not in DRAFT's target list
    order.status = OrderStatus.DRAFT
```

To accept it, list the state among its own targets. An order that is already `CANCELLED` then accepts `CANCELLED` again:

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

## Change the status with other fields

Change the fields in an [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) block:

```
from protean import atomic_change


def place_with_amount():
    order = Order()  # status = OrderStatus.DRAFT

    with atomic_change(order):
        order.status = OrderStatus.PLACED
        order.amount = 100.0
    # On exit: validates DRAFT → PLACED: OK

    return order
```

Make one move in each block. When a block ends, Protean compares the state at its start with the state at its end, so two legal steps can add up to a refused move. A nested block makes its own comparison when it ends, and so does each `raise_()` call on an event-sourced aggregate:

```
def place_and_confirm(order):
    with atomic_change(order):
        order.status = OrderStatus.PLACED  # DRAFT → PLACED (valid step)
        order.status = OrderStatus.CONFIRMED  # PLACED → CONFIRMED (valid step)
    # On exit: validates DRAFT → CONFIRMED: not in DRAFT's allowed list → ValidationError
```

A block that ends in the state it started with passes, even when the state is final. To refuse a repeat, call [`can_transition_to()`](#check-a-move-before-you-make-it) before the block.

## Change the status of an event-sourced aggregate

Assign the state in the event's `@apply` method. `raise_()` checks the move after the method runs:

```
type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED],
        },
        default=OrderStatus.DRAFT,
    )

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id))

    @apply
    def on_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = OrderStatus.PLACED  # Validated on atomic_change exit
```

An event that sets the current state again passes this check. To refuse a repeat, call [`can_transition_to()`](#check-a-move-before-you-make-it) in the business method before `raise_()`.

The first event of a new aggregate can set the field's default, or a state that the default can move to.

## Check a move before you make it

Call `can_transition_to()` to learn whether a move is legal, for example to show a client the actions it can take. For an order in `DRAFT`:

```
def show_moves(order):
    print(order.can_transition_to("status", OrderStatus.SHIPPED))  # False
    print(order.can_transition_to("status", OrderStatus.PLACED))  # True
```

## Declare several status fields

Give each status field its own Enum and its own map. Protean checks each field by itself:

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

[Enum fields and `transitions`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#status) lists the rules for a map, the error messages and the elements that refuse a map.

______________________________________________________________________

See also

**Reference:** [Fields with status transitions](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#status): Field options and argument details.

**Related guides:**

- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that complement transition enforcement.
- [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): The `__setattr__` mechanism that triggers validation.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How `raise_()` and `@apply` interact with `atomic_change`.
