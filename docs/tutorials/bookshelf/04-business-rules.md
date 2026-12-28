# Chapter 4: Business Rules and Invariants

We add invariants to our Order aggregate so that orders cannot be empty, and
shipped orders cannot be modified.

## Post-Invariants: Validating State

Let's add a rule: every order must have at least one item. A
**post-invariant** is checked *after every state change*, on creation and on
every subsequent mutation:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch04/domain.py:aggregate"
```

The `order_must_have_items` invariant runs whenever the Order is created
or modified. If the items list is empty, it rejects the change:

```pycon
>>> Order(customer_name="Alice")
ValidationError: {'_entity': ['An order must contain at least one item']}
```

Notice that the invariant runs automatically. We don't call it ourselves.
Protean guarantees that the aggregate is always in a valid state.

## Aggregate Methods

Rather than mutating aggregate fields directly, we encapsulate behavior
in methods:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch04/domain.py:behaviour_methods"
```

Methods become the **public API** of the aggregate. External code calls
`order.confirm()` rather than `order.status = "CONFIRMED"`. This keeps
business logic inside the aggregate where invariants can enforce it.

## Pre-Invariants: Guarding Transitions

A **pre-invariant** is checked *before* state changes are applied. We
use it to prevent invalid operations:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch04/domain.py:pre_invariant"
```

The pre-invariant rejects any change to an order once the order has been
shipped:

```pycon
>>> order.ship()
>>> order.customer_name = "Bob"
ValidationError: {'_entity': ['Cannot modify an order that has been shipped']}
```

## Putting It Together

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch04/domain.py:usage"
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
=== Field Validation ===
Caught: {'customer_name': ['is required']}
Caught: {'status': ["Value 'INVALID_STATUS' is not a valid choice. ..."]}

=== Post-Invariant: Must Have Items ===
Caught: {'_entity': ['An order must contain at least one item']}

=== Aggregate Methods ===
Order: Alice, 2 items
Status: PENDING
After confirm: CONFIRMED
After ship: SHIPPED

=== Pre-Invariant: Cannot Modify Shipped ===
Caught: {'_entity': ['Cannot modify an order that has been shipped']}

All checks passed!
```

Protean enforces every rule automatically, so the aggregate never enters an
invalid state.

## What We Built

- **Post-invariants** (`@invariant.post`) that validate state after every
  change, keeping the aggregate always consistent.
- **Pre-invariants** (`@invariant.pre`) that guard state transitions,
  preventing invalid operations.
- **Aggregate methods** that encapsulate business logic and serve as the
  public API for state changes.

We now have a rich domain model with aggregates, entities, value objects,
and business rules.

!!! success "DDD Milestone"
    You have built a complete **DDD domain model**, aggregates, entities, value
    objects, and invariants. These concepts are the foundation for every
    Protean application, regardless of architecture.

    If you are following the **DDD** pathway, read
    [Application Services](../../guides/change-state/application-services.md) next.
    That guide shows you how to wire use cases. See the
    [DDD Pathway](../../guides/pathways/ddd.md) for the full reading order.

    The remaining chapters send requests through Commands and add
    Projections for separate read models.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 4"

    ```python
    --8<-- "guides/getting-started/tutorial/ch04/domain.py:full"
    ```

## Next

[Chapter 5: Commands and Handlers →](05-commands.md)
