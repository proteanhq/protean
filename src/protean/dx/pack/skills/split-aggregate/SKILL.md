---
name: split-aggregate
description: Split an oversized aggregate into two along its consistency boundary. Detects an aggregate that has grown two concerns and too many entities, extracts the second concern into its own aggregate, links the two by identity, and carries the cross-aggregate step with a domain event. Use when the user says "split this aggregate", "my aggregate is too big", "extract an aggregate", "aggregate has too many entities", "AGGREGATE_TOO_LARGE", "CROSS_AGGREGATE_REFERENCE", "one aggregate two concerns", "break up a large aggregate", or when an audit reports an aggregate over the size limit or a reference that crosses an aggregate boundary.
license: Apache-2.0
compatibility: "Requires Python 3.12+, protean framework"
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [aggregate, refactor-move-logic-to-aggregate, event, domain-service]
  diagnostic_codes: [AGGREGATE_TOO_LARGE, CROSS_AGGREGATE_REFERENCE]
---

# Split Aggregate

> **Illustrative, guided refactoring.** This is a before→after walkthrough.
> Recognize the smell, pick the seam yourself, and apply the change by hand; the
> framework does not transform the code for you. The `split_order_before/domain.py`
> asset is the oversized starting point; `split_order_after/domain.py` is the target.

An aggregate should hold one consistency boundary. When it grows a second
concern, with its own entities and its own lifecycle, the cluster gets large and
`check` reports `AGGREGATE_TOO_LARGE`: it counts more child entities in one
cluster than `[lint] aggregate_size_limit` allows (default five). That count is
the signal to split.

## Before: one aggregate, two concerns

[split_order_before/domain.py](assets/split_order_before/domain.py) is an `Order` that carries
both the order concern (items, discounts, gift wraps) and the fulfilment concern
(packages, tracking events, delivery attempts). Six child entities in one
cluster, over the default limit of five, so `check` reports it:

```
AGGREGATE_TOO_LARGE  Aggregate `Order` has 6 entities (limit: 5)
```

## Pick the seam

The seam is the invariant boundary. Read the entities and group the ones that
must stay consistent together in one transaction. In the Order example, the
order concern is one such group and the fulfilment concern is another. A change
to a tracking event can commit on its own without a discount changing at the
same time, so they are two boundaries and belong in two aggregates.

When the boundary is unclear, use lifecycle as the tiebreak: state that is
created, changed, and retired on a different schedule is a second aggregate. The
[finding-the-seam](references/finding-the-seam.md) reference covers both rules in
full.

## After: two aggregates, linked by identity and an event

[split_order_after/domain.py](assets/split_order_after/domain.py) extracts the fulfilment
concern into a `Shipment` aggregate. Each cluster now holds three entities, under
the limit, so `AGGREGATE_TOO_LARGE` is gone.

### 1. Move the second concern into its own aggregate

Create the new aggregate and move the extracted entities under it with
`part_of`. The entity classes are unchanged; only their parent changes. The rule
that nothing goes out for delivery before it is packed spans two of the moved
entities, which is why they share one aggregate:

```python
from datetime import datetime

from protean import Aggregate, Command, Entity, Event, EventHandler
from protean.exceptions import ValidationError


class Shipment(Aggregate):
    order_id: str = field(identifier=True, max_length=36)  # The id of its Order
    status: str = field(max_length=20, default="pending")

    packages: list["Package"] = field(default_factory=list)
    tracking_events: list["TrackingEvent"] = field(default_factory=list)
    delivery_attempts: list["DeliveryAttempt"] = field(default_factory=list)

    @classmethod
    def start(cls, order_id: str) -> "Shipment":
        return cls(order_id=order_id, status="pending")

    @invariant.post
    def cannot_be_delivered_before_it_is_packed(self) -> None:
        if self.delivery_attempts and not self.packages:
            raise ValidationError(
                {
                    "delivery_attempts": [
                        "A shipment cannot be delivered before it is packed"
                    ]
                }
            )


class Package(Entity, part_of="Shipment"):
    weight_kg: float = field(min_value=0.0)


class TrackingEvent(Entity, part_of="Shipment"):
    status: str = field(max_length=50)
    note: str | None = field(max_length=200, default=None)


class DeliveryAttempt(Entity, part_of="Shipment"):
    attempted_at: datetime | None = None
    outcome: str = field(max_length=50)
```

### 2. Link by identity

`Shipment` names the order it fulfils by holding the order's id in its
`order_id: str` field. An annotation that names the `Order` root raises
`IncorrectUsageError`. An old `Reference` field to the root would reach across the
boundary, which is what `check` reports as `CROSS_AGGREGATE_REFERENCE`:

```python
# fragment
# Wrong: naming the other aggregate raises IncorrectUsageError.
order: Order
```

The identity field carries the link and keeps the two aggregates as separate
loading and locking units. Load the `Order` through its own repository when a
`Shipment` needs it.

In this example an order has one shipment, so `order_id` is also `Shipment`'s
own identity (`identifier=True`). Pick that deliberately: it is what makes the
step below safe to repeat. Where an order can ship in several parcels, give
`Shipment` its own id and keep `order_id` a plain required field. The
guard below has to change with it: `order_id` no longer names one shipment, so
it cannot be the retry key either, and refusing every repeated `order_id` would
refuse the second parcel too. Carry a deterministic shipment id on the command
and look that up instead.

### 3. Carry the cross-aggregate step with a domain event

The two aggregates commit in separate transactions, so the step that spans them
happens as two writes joined by an event. `Order` raises `OrderPlaced` when it is
placed. An event handler in `Order`'s own cluster reacts and issues a
`StartShipment` command, and `Shipment`'s command handler starts the shipment.

After the split, `Order` keeps only the order concern: its items, discounts and
gift wraps. It raises `OrderPlaced`, and `StartShipment` is a command on
`Shipment`:

```python
from decimal import Decimal


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_id: str
    total: Decimal = field(precision=19, scale=4)


class Order(Aggregate):
    customer_id: str
    total: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="draft")

    items: list["OrderItem"] = field(default_factory=list)
    discounts: list["Discount"] = field(default_factory=list)
    gift_wraps: list["GiftWrap"] = field(default_factory=list)

    @classmethod
    def place(cls, order_id: str, customer_id: str, total: Decimal) -> "Order":
        order = cls(id=order_id, customer_id=customer_id, total=total, status="placed")
        order.raise_(
            OrderPlaced(order_id=order.id, customer_id=customer_id, total=total)
        )
        return order

    @invariant.post
    def total_must_not_be_negative(self) -> None:
        if self.total < 0:
            raise ValidationError({"total": ["Order total cannot be negative"]})


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: Decimal = field(precision=19, scale=4, min_value=0)


class Discount(Entity, part_of="Order"):
    code: str = field(max_length=50)
    amount: Decimal = field(precision=19, scale=4, min_value=0)


class GiftWrap(Entity, part_of="Order"):
    style: str = field(max_length=50)


class StartShipment(Command, part_of="Shipment"):
    order_id: str = field(max_length=36)
```

The event handler in `Order`'s cluster issues the command:

```python
class ShipmentInitiation(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        current_domain.process(StartShipment(order_id=event.order_id))
```

Events are delivered at least once, so write the receiving end to survive a
repeat. `OrderPlaced` can arrive twice, which reissues `StartShipment`, so
`Shipment`'s command handler returns without doing anything when the shipment is
already open:

```python
from protean import CommandHandler
from protean.exceptions import ObjectNotFoundError


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(StartShipment)
    def start_shipment(self, command: StartShipment) -> None:
        repository = current_domain.repository_for(Shipment)
        try:
            repository.get(command.order_id)
        except ObjectNotFoundError:
            repository.add(Shipment.start(command.order_id))
        else:
            return   # already open; starting over would discard its progress
```

Without both the deterministic id and this guard, a second delivery inserts a
second shipment for the same order. See
[Idempotent Event Handlers](https://docs.proteanhq.com/patterns/idempotent-event-handlers/)
for the full set of strategies.

The handler stays in `Order`'s cluster because it reacts to `Order`'s own event.
A handler that reacts to another cluster's event trips
`EVENT_HANDLER_FOREIGN_EVENT`; for a flow with several causally dependent steps,
reach for a process manager. See [event](../event/SKILL.md) for raising the event
and [domain-service](../domain-service/SKILL.md) for a step whose logic spans
both aggregates.

## Related skills

- [aggregate](../aggregate/SKILL.md): the aggregate and its consistency boundary.
- [refactor-move-logic-to-aggregate](../refactor-move-logic-to-aggregate/SKILL.md):
  the companion refactor for logic that has leaked out of an aggregate.
- [event](../event/SKILL.md): the domain event that links the two aggregates.
- [domain-service](../domain-service/SKILL.md): for business logic that spans two
  aggregates once they are split.

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and
  resolve what it reports, including any `AGGREGATE_TOO_LARGE` or
  `CROSS_AGGREGATE_REFERENCE`.
