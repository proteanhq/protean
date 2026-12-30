# Chapter 6: Events and Reactions

We define domain events, raise them from aggregates, and build event handlers
that react automatically, creating Inventory records whenever a book is added
to the catalog. We wire everything through the command pipeline introduced in
Chapter 5.

!!! note "Events in DDD and CQRS"
    Domain events and event handlers are a core DDD concept, so they are used
    in **both** the DDD and CQRS approaches. The difference is in how events
    get triggered. In CQRS, commands flow through handlers that invoke
    aggregate methods. On the DDD pathway, Application Services do the same
    job directly.

## Defining Events

When a book is added to the catalog, we want to record that fact as a
**domain event**. Events are named in past tense, because they describe
something that already happened:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:book_event"
```

## Raising Events from Aggregates

Events are raised inside aggregate methods using `self.raise_()`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:book_aggregate"
```

When `add_to_catalog()` is called, the `BookAdded` event is collected on the
aggregate. It will be dispatched when the aggregate is persisted. As a result,
events are never lost due to transaction failures.

Let's also raise events from the Order aggregate:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:order_aggregate"
```

And define the Order events:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:order_events"
```

## The Inventory Aggregate

Before we build the event handler, we need an aggregate for it to create. Let's
create an `Inventory` aggregate:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:inventory"
```

## Reacting with Event Handlers

An **event handler** listens for specific events and performs side
effects. Let's create one that stocks inventory when a book is added:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:book_event_handler"
```

Notice that the handler is registered with `part_of=Book`. It listens to events
from the Book aggregate. When a `BookAdded` event is raised, the
`on_book_added` method runs automatically and creates an inventory record.

We can also handle Order events to send notifications:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:order_event_handler"
```

A single event handler class can handle multiple event types.

## Commands for the Full Flow

Just like Chapter 5, we define commands and handlers for every state
change. Here are the commands for placing, confirming, and shipping
orders:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:commands"
```

And the command handlers that orchestrate the flow:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:command_handlers"
```

The `BookCommandHandler` calls `book.add_to_catalog()` which raises the
`BookAdded` event. The `OrderCommandHandler` loads the order from the
repository, calls the domain method, and persists the result. The events are
dispatched automatically on save.

## End-to-End Flow

Let's see the complete flow: adding a book triggers inventory creation, and
order lifecycle events trigger notifications. The code runs every operation
with `domain.process()`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch06/domain.py:usage"
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
Adding book to catalog...
  [Inventory] Stocked 10 copies of 'The Great Gatsby'
  Inventory: The Great Gatsby, qty=10

Placing an order...
Confirming order...
  [Notification] Order e5f6g7h8-... confirmed for Alice Johnson
Shipping order...
  [Notification] Order e5f6g7h8-... shipped to Alice Johnson

All checks passed!
```

Notice that we never called the event handlers ourselves. They ran
automatically when events were raised and the aggregate was persisted. The Book
aggregate knows nothing about Inventory; the event handler provides the
decoupling. As in Chapter 5, every operation runs as an explicit command.

## What We Built

- **`BookAdded`**, **`OrderConfirmed`**, **`OrderShipped`** events, immutable facts recorded when state
  changes.
- **`self.raise_()`**: Raises events from aggregate methods.
- **`BookEventHandler`**: Reacts to `BookAdded` by creating inventory.
- **`OrderEventHandler`**: Reacts to order lifecycle events.
- **`PlaceOrder`**, **`ConfirmOrder`**, **`ShipOrder`** commands, each one sent with `domain.process()`.
- A fully decoupled flow where adding a book automatically stocks
  inventory.

In the next chapter, we will build a read-optimized projection for browsing the
book catalog. The read side of CQRS.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 6"

    ```python
    --8<-- "guides/getting-started/tutorial/ch06/domain.py:full"
    ```

## Next

[Chapter 7: Projections and Projectors →](07-projections.md)
