# Invariants

An invariant is a business rule or condition that must always hold true within a domain concept. Invariants protect the consistency and validity of the domain model. They are the reason [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) exist. The aggregate boundary is drawn around the data that must be consistent to satisfy a set of invariants.

If a system allows an order total to disagree with the sum of its line items, or permits a bank account balance to go negative when the account type forbids it, the domain model has failed at its most fundamental job. Invariants prevent these invalid states from ever occurring.

## Types of Invariants

Invariants operate at different levels of granularity:

- **Field-level constraints**: Basic type and format rules: an email must be a valid format, a quantity must be positive, a status must be one of an enumerated set of values. These are the simplest invariants and are enforced at the field level.
- **Value object invariants**: Rules within a single value object that ensure the concept it represents is always valid. A `Money` value object might enforce that the amount is non-negative and the currency code is a recognized ISO standard.
- **Aggregate-level invariants**: Rules spanning multiple objects within the aggregate cluster. The sum of line item totals must equal the order total. A reservation cannot overlap with another reservation for the same resource. These are the invariants that define why certain objects are grouped into the same aggregate.
- **Cross-aggregate invariants**: Rules spanning multiple aggregates. An order can only be placed if the customer's credit limit allows it, but the customer and the order are separate aggregates. A single transaction cannot enforce these invariants, so you enforce them through eventual consistency via [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md).

## The Always-Valid Guarantee

Protean enforces a strict design principle: **an aggregate cluster can never exist in an invalid state.** Protean checks the field constraints, value object rules, and aggregate invariants you define after every single field change. They hold at all times, and you do not need to ask for validation explicitly.

This works because Protean intercepts every attribute assignment on aggregates and entities. When you write `order.total_amount = 50.0`, the framework automatically:

1. **Runs pre-invariants** (`@invariant.pre`) on the aggregate root before the field is set.
1. **Validates the field value** against its type, constraints (`required`, `max_length`, `min_value`, `choices`), and any custom validators.
1. **Sets the field.**
1. **Runs post-invariants** (`@invariant.post`) on the aggregate root after the field is set.

If any check fails, a `ValidationError` is raised and the field is not changed. The aggregate stays in its previous valid state.

This enforcement is **recursive across the entire aggregate cluster.** When an invariant runs on the aggregate root, Protean also runs invariants on all associated entities (via `HasOne` and `HasMany`). A child entity deep within the cluster cannot silently violate its own invariants. They are checked whenever the aggregate root's invariants are checked.

```
from protean import invariant
from protean.exceptions import ValidationError


class Order(Aggregate):
    total_amount = Float(required=True)
    items = HasMany("OrderItem")

    @invariant.post
    def total_must_equal_sum_of_items(self):
        expected = sum(item.subtotal for item in self.items)
        if self.total_amount != expected:
            raise ValidationError({"_entity": ["Total should be sum of item prices"]})


class OrderItem(Entity, part_of=Order):
    subtotal = Float(required=True)


def change_total_alone():
    order = Order(
        total_amount=100.0,
        items=[OrderItem(subtotal=60.0), OrderItem(subtotal=40.0)],
    )

    try:
        # This raises ValidationError -- the invariant fires immediately
        order.total_amount = 50.0  # But items sum to 100.0
    except ValidationError as exc:
        print(exc.messages["_entity"])  # ['Total should be sum of item prices']

    return order.total_amount  # Still 100.0
```

### Batching Changes with `atomic_change`

Sometimes you need to make multiple related changes that would individually violate an invariant but are collectively valid. Protean provides the `atomic_change` context manager for this:

```
from protean.core.aggregate import atomic_change


def change_total_with_items(order):
    with atomic_change(order):
        order.total_amount = 120.0  # Would fail invariant alone
        order.add_items(OrderItem(subtotal=20))  # But together they're consistent
    # Invariants checked ONCE on exit -- both changes are valid together
```

Inside the block, invariant checks are suspended. A pre-check runs on entry and a post-check runs on exit. If the post-check fails, a `ValidationError` is raised.

### Why This Matters

The always-valid guarantee means you can mutate aggregates safely anywhere in your code without worrying about putting them into an inconsistent state. You don't need to remember to call a `validate()` method. You don't need to check validity before persisting. The aggregate refuses to accept invalid changes.

The always-valid guarantee has several consequences for application design:

- **Named methods on aggregates are safe by default**: A method like `order.place()` can set multiple fields, and Protean checks invariants on each assignment to catch any inconsistency (or use `atomic_change` for batched mutations).
- **Handlers can't corrupt domain state**: Even if a command handler sets fields directly rather than using named methods, invariants will still fire.
- **Testing is simpler**: You can test invariants by directly setting fields and asserting that `ValidationError` is raised. No need to go through handlers or repositories.

## Invariants Define Aggregate Boundaries

The most important design principle for aggregates is this: **group together the data that must be consistent to enforce an invariant.**

If two pieces of data never need to be consistent within the same transaction, they likely belong in different aggregates. If they do need to be consistent, they must be in the same aggregate so that invariants can be checked atomically.

This is why aggregates should be small. The fewer invariants an aggregate enforces, the smaller its consistency boundary, and the less contention it creates in a concurrent system.

## Invariants and Domain Events

When invariants span aggregate boundaries, they cannot be enforced synchronously. Instead, one aggregate raises an event, and another aggregate reacts by enforcing its own invariants based on the event data. This leads to eventual consistency, a deliberate trade-off between strict transactional consistency and system scalability.

For example, when an `Order` is placed, it raises an `OrderPlaced` event. An event handler for the `Inventory` aggregate reacts by checking whether sufficient stock exists and reserving it. If stock is insufficient, the inventory aggregate raises its own event, which may trigger a compensation action on the order.

## Further Reading

- [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): How the four validation layers work and what the always-valid guarantee means for your code
- [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Invariant enforcement within aggregate boundaries
- [Invariants Guide](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Implementing invariants in Protean
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Where different types of validation belong
