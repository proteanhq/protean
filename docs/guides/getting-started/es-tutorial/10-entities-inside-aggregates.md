# Chapter 10: Entities Inside Aggregates

Business accounts can have multiple authorized signatories. People who are
allowed to operate the account. Each signatory has a name, role, and email. Now
we add an **entity** inside the Account aggregate and learn how event-sourced
aggregates handle child entities through events.

## Defining the Entity

An entity is an object with identity that is part of an aggregate:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch10/domain.py:entity"
```

The entity is declared with `part_of=Account`. It cannot exist independently.
It is always accessed and persisted through its parent aggregate.

## Events for Entity Operations

Adding and removing signatories are state changes, so the aggregate raises an
event for each one:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch10/domain.py:signatory_events"
```

## Connecting Entities to the Aggregate

The `Account` aggregate declares a collection of signatories with a `list[...]`
annotation, which Protean builds into a `HasMany` field.
Its `@apply` handlers add entities to that collection and remove them:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch10/domain.py:signatories_field"
--8<-- "guides/getting-started/es-tutorial/ch10/domain.py:add_signatory"
--8<-- "guides/getting-started/es-tutorial/ch10/domain.py:on_signatory_added"
```

Key points:

- **`self.add_signatories()`** is a dynamic method injected by
  the `HasMany` field. It adds a child entity to the collection.
- During **event replay** (`from_events()`), the same `@apply` handler
  runs, rebuilding the entity collection from events.
- Protean generates an identifier for each signatory, because the handler passes none.
  Each replay generates a new one. To keep the same identifier, carry it on the event
  and pass it to the entity in the handler.

## The Rule

In event-sourced aggregates, **every state change happens through an event**,
including entity creation and removal. You never modify the `signatories`
collection directly. You raise an event, and the `@apply` handler does the
mutation.

Because the `@apply` handler makes every change, each replay gives the same
signatories, with the same names, roles and emails.

## What We Built

- An **AuthorizedSignatory** entity inside the Account aggregate.
- **`HasMany`** to declare entity collections.
- Events for entity lifecycle (**SignatoryAdded**, **SignatoryRemoved**).
- `@apply` handlers that use **`self.add_signatories()`** and
  **`self.remove_signatories()`**.
- The principle that entity changes flow through events, just like
  all other state.

That completes Part II. We have a growing platform with projections, event
handlers, async processing, cross-aggregate coordination, and child
entities. In Part III, we will face real-world challenges: changing
requirements, performance problems, regulatory inquiries, and external
integrations.

## Full Source

??? example "fidelis.py after chapter 10"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch10/domain.py:full"
    ```

## Next

[Chapter 11: Upcasting Events When Requirements Change →](11-event-upcasting.md)
