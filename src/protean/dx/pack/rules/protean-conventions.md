---
description: Core Protean framework conventions — always active when writing Protean application code
globs: "**/*.py"
---

# Protean Conventions

## Naming

- **Commands** use imperative verbs: `PlaceOrder`, `CancelSubscription`, `AddLineItem`
- **Events** use past tense: `OrderPlaced`, `SubscriptionCancelled`, `LineItemAdded`
- **Aggregates, Entities, Value Objects** use domain nouns: `Order`, `LineItem`, `Money`
- **Handlers** are named after what they handle: `PlaceOrderHandler`, `OrderPlacedHandler`

## References

- Use **string references** for `part_of` on commands and events, to avoid
  circular imports. A handler or repository usually passes the aggregate class
  when it is in scope. A string works there too and resolves at `init`:
  ```python
  # Good
  class OrderPlaced(Event, part_of="Order"): ...

  # Bad — causes circular import issues
  class OrderPlaced(Event, part_of=Order): ...
  ```

## Fields

- Declare a field with a type annotation. Put its rules and its default in
  `field()` from `protean.fields`:
  ```python
  class Post(Aggregate):
      id: str = auto(identifier=True)
      title: str = field(max_length=200)
      summary: str | None = field(max_length=500, default=None)
      view_count: int = field(min_value=0, default=0)
      comments: list["Comment"] = field(default_factory=list)
  ```
- A field with no default is required. `| None = None` makes it optional
- Give a list or a dict its default with `field(default_factory=list)` or `field(default_factory=dict)`
- Use `auto(identifier=True)` for an id that Protean generates, and `field(identifier=True, max_length=36)` for a `str` id that the caller passes
- Annotate with the value object or entity class to hold one. Hold another aggregate by its id: `customer_id: str`
- Change a child list with the list's own operations: `self.items.append(item)`, `self.items.remove(item)`

## Invariants

- One business rule per `@invariant` decorator — keep them granular
- Use `@invariant.post` for most invariants (checked after state changes)
- Use `@invariant.pre` sparingly (checked before state changes, not during init)
- Document the business rule in the invariant method's docstring

## Aggregates

- Aggregates are **transaction boundaries** — one aggregate per transaction
- All state mutations go through aggregate methods, never directly on entities
- Keep aggregates small — large aggregates signal a modeling problem

## Domain Context

- Always wrap domain operations in `domain.domain_context()`
- In tests, import elements from the project package and set up the domain with `DomainFixture` from `protean.integrations.pytest`. A test module declares no element classes
