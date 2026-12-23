# Invariants

An invariant is a business rule or condition that must always hold true within a domain concept. Invariants protect the consistency and validity of the domain model. They are the reason [aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) exist. The aggregate boundary is drawn around the data that must be consistent to satisfy a set of invariants.

If a system allows an order total to disagree with the sum of its line items, or permits a bank account balance to go negative when the account type forbids it, the domain model has failed at its most fundamental job. Invariants prevent these invalid states from ever occurring.

## Types of Invariants

Invariants operate at different levels of granularity:

- **Field-level constraints**: Basic type and format rules: an email must be a valid format, a quantity must be positive, a status must be one of an enumerated set of values. These are the simplest invariants and are enforced at the field level.
- **Value object invariants**: Rules within a single value object that ensure the concept it represents is always valid. A `Money` value object might enforce that the amount is non-negative and the currency code is a recognized ISO standard.
- **Aggregate-level invariants**: Rules spanning multiple objects within the aggregate cluster. The sum of line item totals must equal the order total. A reservation cannot overlap with another reservation for the same resource. These are the invariants that define why certain objects are grouped into the same aggregate.
- **Cross-aggregate invariants**: Rules spanning multiple aggregates. A rule that reads another aggregate, such as "the customer's credit limit covers this order", is checked in a [domain service](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md), which is Layer 4 in [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/#layer-4-handler-and-service-guards). A rule that changes two aggregates uses [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md), as [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md) describes.

## The Always-Valid Guarantee

An aggregate cluster can never exist in an invalid state, because Protean checks its rules on every field assignment, as [How it works](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#how-it-works) describes. To change several fields that are valid only together, use [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes).

## Invariants Define Aggregate Boundaries

The most important design principle for aggregates is this: **group together the data that must be consistent to enforce an invariant.**

If two pieces of data never need to be consistent within the same transaction, they likely belong in different aggregates. If they do need to be consistent, they must be in the same aggregate so that invariants can be checked atomically.

This is why aggregates should be small. The fewer invariants an aggregate enforces, the smaller its consistency boundary, and the less contention it creates in a concurrent system.

## Invariants and Domain Events

When a rule changes two aggregates, the first aggregate raises an event. The second aggregate reacts by enforcing its own invariants based on the event data. This leads to eventual consistency, a deliberate trade-off between strict transactional consistency and system scalability.

For example, when an `Order` is placed, it raises an `OrderPlaced` event. An event handler for the `Inventory` aggregate reacts by checking whether sufficient stock exists and reserving it. If stock is insufficient, the inventory aggregate raises its own event, which may trigger a compensation action on the order.

## Further Reading

- [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): How the four validation layers work and what the always-valid guarantee means for your code
- [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Invariant enforcement within aggregate boundaries
- [Invariants Guide](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Implementing invariants in Protean
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Where different types of validation belong
