# Design Small Aggregates

## The problem

The most common structural mistake in Domain-Driven Design is an aggregate that
is too big. Grouping related things feels right: a customer really does have
orders, addresses, payment methods, and loyalty points, so they all go into one
`Customer`.

That instinct gives you an aggregate that demos well and fails in production:

- **Everything contends for one lock.** Saving an aggregate writes the whole
  object graph as a unit, so changing a shipping address, adding a loyalty
  point, and placing an order all lock the same row. Two users touching
  unrelated parts of one customer queue behind each other for no reason.

- **Every read pays for the whole graph.** Changing a customer's email loads
  their orders, addresses, payment methods, and loyalty history first. You
  transfer, deserialize, and hold in memory the whole aggregate, even when the
  job needs only a small part of it.

- **Transactions grow with it.** More data in a transaction means more chance
  of a conflict, a lock held longer, and more work thrown away on rollback. In
  an event-sourced system it also means a long stream that is slow to replay.

- **You end up enforcing invariants nobody asked for.** Data belongs in an
  aggregate only when it has to stay consistent with the rest of the aggregate.
  Most relationships do not. Does an email change have to be atomic with the
  order history? Almost never. A big aggregate guarantees consistency the
  business never wanted.

- **It sets hard.** Once other code depends on the shape, splitting it is a
  large piece of work. By then, commands, events, handlers, and projections all
  depend on the aggregate's internal structure, so you have to migrate all of
  them to move one boundary.

All five problems have one cause: you drew the boundary around **what relates
to what**, but it should follow **what has to stay consistent**.

---

## The pattern

Design aggregates around **consistency boundaries**, not data relationships.

Keep in an aggregate only the data that has to change together, in one
transaction, to hold a business rule. Everything else moves out: into its own
aggregate referenced by identity, or into a value object where a copy of the
data at that moment is what you want.

```
Wrong mental model:
  "These things are related, so they belong in the same aggregate."

Right mental model:
  "These things must be consistent with each other in the same transaction,
   so they belong in the same aggregate."
```

### The consistency boundary test

Before you add anything to an aggregate, ask:

> "If this data changes, must it be atomically consistent with the rest of the
> aggregate in the same transaction?"

If the answer is no, it belongs somewhere else.

Take an e-commerce system:

| Concept | Must be consistent with Order in same transaction? | Belongs in Order aggregate? |
|---------|----------------------------------------------------|-----------------------------|
| Order line items | Yes, adding an item must update the total | **Yes** |
| Order status | Yes, status transitions have invariants | **Yes** |
| Customer profile | No, customer name can change independently | **No** |
| Shipping address | Depends, immutable snapshot at order time? | Maybe (as a value object) |
| Inventory count | No, inventory is a separate concern | **No** |
| Payment record | No, payment is processed asynchronously | **No** |
| Product catalog | No, product details are reference data | **No** |

Order keeps an ID, its line items, a status, a total, and perhaps a snapshot of
the shipping address as it was at the time. Everything else is its own
aggregate, referenced by identity.

---

## Reference by identity

When one aggregate needs to know about another, store its **identity**, never
the object. This is what lets you keep aggregates small and still model the
relationships between them.

### The anti-pattern: embedding aggregates

```python
# fragment
# Anti-pattern: Customer embedded inside Order as a child entity
class Customer(Entity, part_of="Order"):
    name: str
    email: str


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer: Customer | None = None  # Embeds the entire Customer
    items: list[OrderItem] = field(default_factory=list)
    status: str = "pending"
    total: float = 0.0
```

Which gives you:

- Loading an Order loads the whole Customer with it
- Changing the Customer's email means loading the Order
- Order and Customer share one transaction boundary
- You cannot scale their storage separately

### The pattern: reference by identity

```python
--8<-- "patterns/design-small-aggregates/001/domain.py:order"
```

Now the Order knows *which* customer placed it without owning or embedding
them. The `customer_id` field holds the identity and nothing more. Its annotation
is the type of the Customer's identity, a string, integer, or UUID.

### When you need data, not the aggregate

Sometimes a handler needs data from another aggregate to decide something. The
instinct is to embed it. You have three better options.

**Option 1: Include the data in the command.**

The caller already holds the data, so it goes in the command:

```python
--8<-- "patterns/design-small-aggregates/001/domain.py:command"
```

The handler never loads the Customer. The command carries everything the Order
needs.

**Option 2: Store a snapshot as a value object.**

When you want another aggregate's data frozen as it was:

```python
--8<-- "patterns/design-small-aggregates/002/domain.py:snapshot"
```

`CustomerSnapshot` is a value object: immutable, embedded, and holding the
customer's details as of the moment the order was placed. Later profile edits
do not touch it.

**Option 3: Look up in a read model.**

When your handler needs the other aggregate's data to decide, and a slightly
out-of-date copy is acceptable, query a projection:

```python
--8<-- "patterns/design-small-aggregates/001/domain.py:read_model"
```

You read what you need without tying Order to Customer. A projector runs after
the event it reacts to, so the view can trail the aggregate it reflects. Query
a projection only where that delay is acceptable. Where the delay is not
acceptable, make the decision inside the other aggregate.

---

## What Protean gives you

Protean gives you four pieces for keeping aggregates small:

### Identity fields

`OrderId` is the type of an order's identity. `Shipment` holds the identity of
its `Order` in an `OrderId` field and does not embed the `Order`:

```python
--8<-- "patterns/design-small-aggregates/003/domain.py:identifiers"
```

Each aggregate stands alone, and the relationships between them are
identities.

### Entities for real composition

When data really does belong inside the aggregate, because it has to be
consistent in the same transaction, use entities:

```python
--8<-- "patterns/design-small-aggregates/004/domain.py:entities"
```

`Order` contains `OrderItem` because:

- Adding or removing one has to update the order's total in the
  same transaction
- The order has rules about its items, such as needing at least one
- An item does not exist without its order

### Value objects for embedded data

When data describes part of the aggregate but has no identity of its own:

```python
--8<-- "patterns/design-small-aggregates/005/domain.py:value_objects"
```

`ShippingAddress` is embedded as a value object, a frozen record of where this
order goes. It does not point at an `Address` aggregate, because the order
needs the address *as it was when the order was placed*, even after the
customer changes it.

### Domain events across aggregates

When something in one aggregate has to change another, raise a domain event:

```python
--8<-- "patterns/design-small-aggregates/006/domain.py:events"
```

`Order` knows nothing about `CustomerLoyalty`. It raises an event. The event
handler stays with `Order`, the aggregate that owns the event, and issues an
`AwardPoints` command. `CustomerLoyalty`'s own command handler updates the
points. You can deploy, scale, and test `Order` and `CustomerLoyalty` on
their own.

The same `OrderPlaced` can arrive twice, so the loyalty command handler returns
without changes when it has already applied that order, as
[Idempotent Event Handlers](idempotent-event-handlers.md) describes.

---

## The two-aggregate rule

A rule of thumb: **if an operation looks like it has to change two aggregates,
it probably wants an event instead**.

When you catch yourself loading and changing two aggregates in one handler:

```python
# fragment
# Anti-pattern: modifying two aggregates in one handler
@handle(PlaceOrder)
def place_order(self, command: PlaceOrder):
    order_repo = current_domain.repository_for(Order)
    order = Order.from_dict({"order_id": command.order_id, "items": command.items})
    order.place()
    order_repo.add(order)

    # This should NOT be here
    inventory_repo = current_domain.repository_for(Inventory)
    for item in command.items:
        inventory = inventory_repo.get(item.product_id)
        inventory.reserve(item.quantity)
        inventory_repo.add(inventory)
```

Split it. The command handler changes only the Order. An event handler on
`Order` reacts to `OrderPlaced` by issuing a `ReserveStock` command for each
product, and `Inventory`'s command handler does the write:

```python
--8<-- "patterns/design-small-aggregates/007/domain.py:order"
--8<-- "patterns/design-small-aggregates/007/domain.py:split"
```

A well-designed DDD system has this shape: small aggregates, connected by
events and by the commands that event handlers issue.

---

## A worked example

Take a project management system with these requirements:

- A **Project** has a name, description, and status
- A **Team** is assigned to a project and has members
- **Tasks** belong to a project and are assigned to team members
- **Comments** are posted on tasks
- **Time entries** are logged against tasks
- When a task is completed, the project's progress percentage updates

### The naive design

```python
# fragment
# Anti-pattern: everything in one aggregate
class Project(Aggregate):
    name: str
    description: str | None = None
    status: str = "active"
    team: Team | None = None
    tasks: list[Task] = field(default_factory=list)              # Could be hundreds
    time_entries: list[TimeEntry] = field(default_factory=list)  # Could be thousands
    progress: float = 0.0
```

Logging a single time entry loads and saves the whole Project, with every task,
team member, comment, and time entry attached. On a project with 500 tasks and
2,000 time entries that is unusable.

### The refactored design

Put each relationship through the consistency boundary test:

| Concept | Must be atomically consistent with Project? | Decision |
|---------|----------------------------------------------|----------|
| Project name/status | Yes (it IS the project) | Inside Project |
| Team | No; team changes are independent | Separate aggregate |
| Task | No, tasks change independently | Separate aggregate |
| Task comments | No, comments are independent | Inside Task (entity) |
| Time entries | No, logging time is independent | Separate aggregate |
| Progress | Derived, can be eventually consistent | Updated via events |

```python
--8<-- "patterns/design-small-aggregates/008/domain.py:aggregates"
```

Each aggregate is now small:

- **Project**: Just name, status, progress (updated eventually via events)
- **Team**: Members for a project (changes independently of project)
- **Task**: Title, status, comments (comments are entities because they belong
  to the task's consistency boundary)
- **TimeEntry**: Standalone records (no invariant ties them to the task's state)

Completing a task raises an event. The event handler on `Task` issues a
`RecalculateProgress` command, and `Project`'s command handler recounts the
tasks:

```python
--8<-- "patterns/design-small-aggregates/008/domain.py:progress_handler"
```

The command handler counts the rows itself, so running it twice for the same
event gives the same progress. Do not take those counts from a projection
that a projector updates from `TaskCompleted` as well. The event handler on
`Task` and the projector consume the event through separate subscriptions, in
no fixed order. Adding one to the projection's count double-counts the task
when the projector ran first. The same addition gives a stale count when the
projector has not run yet.

---

## When to do something else

### Data that really must be consistent

Sometimes data does have to share an aggregate. An invoice and its line items
always have to agree, because the total has to match the sum of the lines. The
debit and credit of a transfer within one account have to be atomic. Leave those
alone.

The test does not change: must these move together, in one transaction? If yes,
they stay together.

### Small domains

In a small application with a handful of entities and almost no concurrency,
splitting into many aggregates may cost more than it returns. With one user at a
time and a few hundred records, a larger aggregate that keeps the code short is
a fair trade.

Start with the larger aggregate. Split it when contention, performance, or
complexity becomes a problem.

### Event-sourced aggregates

Event-sourced aggregates carry one more concern: stream length. A long-lived
aggregate with thousands of events takes longer to replay, which is a reason to
keep event-sourced aggregates small. Where an aggregate genuinely needs to be
one consistency boundary, reach for snapshots before you split it. Once the
events since the last snapshot reach `snapshot_threshold`, Protean writes a
snapshot during the next load of the aggregate. You can also create a snapshot
by hand (see [Snapshots](../guides/change-state/snapshots.md)).

---

## Common mistakes

### Mistake 1: splitting on UI screens

"The order page shows orders and the customer page shows customer info, so
they should be separate aggregates." That reasoning gives the right split for
the wrong reason. Boundaries come from **business rules**, not screen layout.
Put orders and customers on one page tomorrow and the boundaries should
not move.

### Mistake 2: embedding one aggregate in another {#mistake-2-using-hasonehasmany-across-aggregates}

```python
# fragment
# Mistake: annotating a field with another aggregate
class Order(Aggregate):
    customer: Customer | None = None  # Raises IncorrectUsageError
```

Protean refuses an aggregate class in a field's annotation. An entity class
(`Shipment | None`) or a list of one (`list[OrderItem]`) declares children
**inside** the aggregate. To point at another aggregate, declare a field that
holds its identity:

```python
--8<-- "patterns/design-small-aggregates/009/domain.py:correct"
```

### Mistake 3: splitting too early

A long field list is not a reason to split. A `User` with 15 fields covering
name, email, phone, preferences, and settings is fine when those fields have to
agree with each other. Count of fields is not the test. Consistency is.

---

## Summary

| Aspect | Large Aggregates | Small Aggregates |
|--------|-----------------|-----------------|
| Boundary criterion | Data relationships | Consistency requirements |
| Cross-aggregate reference | Embed (as a child entity) | Identity (`customer_id: str`) |
| Cross-aggregate changes | Same transaction | Domain events |
| Loading cost | Entire object graph | Only what's needed |
| Concurrency | High contention | Low contention |
| Transaction scope | Large (risky) | Small (safe) |
| Scalability | Limited | Independent per aggregate |
| Testability | Requires full graph | Isolated units |

Draw the boundary around what has to stay consistent. Point at other aggregates
by identity, and let domain events carry the work between them.

---

!!! tip "Related reading"
    **Concepts:**

    - [Aggregates](../concepts/building-blocks/aggregates.md): What aggregates are and their core properties.
    - [Entities](../concepts/building-blocks/entities.md): Objects with identity within aggregates.

    **Guides:**

    - [Aggregates](../guides/domain-definition/aggregates.md): Declaring aggregates, adding fields and setting options.
    - [Relationships](../guides/domain-definition/relationships.md): Connecting entities within aggregate boundaries.
    - [Choosing Element Types](../concepts/building-blocks/choosing-element-types.md): Choosing between aggregates, entities, and value objects.
