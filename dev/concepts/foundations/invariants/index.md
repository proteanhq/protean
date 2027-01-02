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

An aggregate cluster can never exist in an invalid state, because Protean checks its rules on every field assignment, as [How it works](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/#how-it-works) describes. Two kinds of write [run no invariant](#writes-that-run-no-invariant). To change several fields that are valid only together, use [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes).

## When Protean Checks an Invariant

A field constraint checks one value. It cannot state a rule such as "a shipment leaves only after the order is confirmed", because that rule reads the state of the whole aggregate. You write such a rule as a method marked `@invariant.pre` or `@invariant.post`, on an aggregate, an entity, a value object or a domain service.

- A **`post` invariant** checks the result. Protean runs it after an aggregate is built and after every change, except [two kinds of write](#writes-that-run-no-invariant).
- A **`pre` invariant** checks whether a change is allowed in the current state. Protean runs it before a change, except those two kinds of write and [the writes that skip only `pre` invariants](#writes-that-skip-only-pre-invariants). It does not run while an aggregate is built, because no earlier state exists.

A value object cannot change, so only its `post` invariants run, when it is built. A domain service runs its `pre` invariants before an operation and its `post` invariants after it.

The aggregate is the root of these checks. A change to a child entity, or to a list of child entities, runs the invariants of the aggregate and of every entity it holds. A rule on the aggregate therefore holds however deep the change is.

### Writes that run no invariant

Two kinds of write run neither `pre` nor `post` invariants:

- An assignment to the link that Protean adds to a child entity, such as `line.order_id = "o-1"`. This applies when the child names its parent by class (`part_of=Order`), and the first field of the parent that holds the child uses a link named `<parent>_<identifier>`. That name is `order_id` for an identifier named `id`, by default or with `via="order_id"`, and `order_code` for an identifier named `code` with `via="order_code"`. An assignment to any other link of a child in an aggregate runs them, and so does an assignment to the parent object, such as `line.order = order`.
- A `del` of a field, such as `del invoice.note`.

Such a write can break a rule without an error. The next change that runs the invariants then raises the error.

### Writes that skip only `pre` invariants

These writes run the `post` invariants and skip the `pre` invariants:

- A write that Protean makes during a save: the time it sets on a field such as `updated_at`, and the changes of an aggregate enricher. A `pre` invariant that refuses changes to a closed aggregate therefore does not stop its save.
- An `atomic_change` block inside another `atomic_change` block on the same aggregate. The outer block ran the `pre` invariants when it started.
- The fields that `DAO.claim()` writes to the aggregates it claims. A `pre` invariant therefore cannot refuse a claim.

### When the invariants of an entity first run

An entity can exist before an aggregate holds it. Until then, Protean checks its fields and its status transitions, and runs none of its invariants. An invariant can read the parent, and the entity has no parent yet.

The entity's `post` invariants first run when it joins the aggregate, through the constructor, a list call or an assignment. Its `pre` invariants first run before the next change to the aggregate. For an entity held by another entity, both start when the outermost entity joins.

An entity that an aggregate refused has not joined it, and can join another aggregate.

## What a Failed Check Undoes

When a check fails, Protean undoes the change that ran it:

- **An assignment.** The field goes back to its previous value. An in-place change to a list, dict or set field counts as an assignment.
- **A list call on child entities**, such as `order.items.append(item)`. The list goes back to its previous children, and a removed child gets its own children back.
- **An [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) block.** Every change that the block made to its aggregate and to the aggregate's child entities is undone. A change that the block made to another aggregate stays.

Protean also removes from the aggregate the events that it raised during the failed change. After a failed change to a field that holds no child entities, the events stay when a `post` invariant saved the aggregate during the change and that save was not rolled back. A save of the aggregate raises `IncorrectUsageError` during a change to a child entity field, such as `order.items.append(item)`. It raises the same error inside an `atomic_change` block and inside a `post` invariant that runs when the block or a `raise_()` call ends. The [save guarantee](https://docs.proteanhq.com/dev/reference/guarantees/#no-save-inside-an-open-change) states the exception for the first event of an event-sourced aggregate.

The same rollback happens when an invariant raises an error other than `ValidationError`, such as a `TypeError` from comparing `None`.

Each assignment is a change of its own. When a method sets two fields and the second assignment fails, the first one stays. An `atomic_change` block makes them one change.

An invariant can itself change the aggregate, and Protean undoes those changes with the failed one. Four kinds of change stay:

- A change to another aggregate.
- A change that a `pre` invariant made as an `atomic_change` block started.
- A change that a `post` invariant made to a second entity of the same aggregate.
- An in-place change that a `post` invariant made to another list, dict or set field of the same entity, such as `self.tags.append("late")`.

The last two stay when they passed their own checks and the failed change was to a field that holds no child entities.

When a constructor raises, Protean restores the child entities passed to it. A child that another aggregate holds stays with that aggregate and keeps its values. A change that your own constructor code made to the other aggregate stays.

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
- [Invariants Guide](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Declaring invariants, changing several fields together, and reading the code of a failure
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Where different types of validation belong
