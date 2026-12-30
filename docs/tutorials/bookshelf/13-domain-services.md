# Chapter 13: Checking Before You Ship with Domain Services

A customer just complained: they ordered five copies of a book, the order was
confirmed, but only three were in stock. The current system confirms orders
blindly. It never checks inventory. We need business logic that spans two
aggregates (Order and Inventory), and that logic does not belong in either
aggregate. It belongs in a **domain service**.

## What Is a Domain Service?

A domain service is a stateless object that encapsulates business logic
spanning two or more aggregates. Unlike aggregates, domain services:

- Have no identity and no lifecycle.
- Are invoked from command handlers or application services.
- Can run pre-invariants and post-invariants for validation.
- Are always associated with the aggregates they coordinate.

### When to Use a Domain Service (vs. an Event Handler)

You might wonder: couldn't we use an event handler to check
inventory when an order is confirmed? The key difference is
**transactional consistency**:

| Approach | Guarantees |
|----------|-----------|
| **Domain service** | Synchronous. Inventory is checked *before* the order is confirmed. If the stock it reads is insufficient, the command fails and the order stays `PENDING`. |
| **Event handler** | Eventually consistent; the order is confirmed first, then the handler runs. If stock is insufficient, you need compensating actions. |

Use a domain service when the business rule says "this must not happen", like
confirming an order without sufficient stock. Use event handlers when the
reaction can happen after the fact.

This chapter uses both. The domain service checks stock and confirms the order.
Reserving the stock changes a second aggregate, Inventory, so it happens in its
own transaction, through an event and a command.

## The Fulfillment Service

Create a new module, `bookshelf/services.py`, for the domain service:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch13/domain.py:service"
```

Let's break down how this works:

1. **`part_of=[Order, Inventory]`**: The service is associated with both
   aggregates. Protean requires domain services to declare which aggregates
   they coordinate.

2. **`__init__`**: The constructor receives the aggregates and calls
   `super().__init__()` with all of them, which keeps them on the service.
   Protean wires the invariants when it registers the class, so they run
   even if a service leaves this call out.

3. **`@invariant.pre`**: The `all_items_in_stock` invariant runs
   *before* `confirm_order()` executes. If any item is out of stock, a
   `ValidationError` is raised and the order is never confirmed. The check
   adds up the order's lines for each title, so two lines for the same book
   are checked against the stock together. Pre-invariants are the domain
   service's main value. They check a rule that spans aggregates before
   anything changes.

4. **`confirm_order()`**: The domain method that performs the mutation. It
   confirms the order, and `Order.confirm()` raises `OrderConfirmed` with the
   customer's name and the quantity ordered for each title. The service does
   not touch Inventory.

## Updating the Command Handler

The `ConfirmOrder` handler now loads inventory records and delegates to
the domain service. In `bookshelf/handlers.py`, replace the `confirm_order`
method of `OrderCommandHandler` and keep its `place_order` and `ship_order`
handlers:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch13/domain.py:handler"
```

The handler's job is orchestration, not business logic:

1. Load the order from the repository. Stop if it is already confirmed, so a
   repeated `ConfirmOrder` changes nothing.
2. Load the relevant inventory records.
3. Pass everything to the domain service.
4. Persist the order. Only the order.

If the inventory check fails, the `ValidationError` propagates to the API
layer. The exception handlers we registered in Chapter 10 then return a
`400 Bad Request` automatically. Nothing was saved, so the order
stays `PENDING`.

A handler changes one aggregate per transaction. The inventory records are
loaded so the service can check them, but they are not saved here.

The handlers find a book's stock by its title, so the tutorial assumes each
title has one inventory record. If two records share a title, the reservation
below fails with `TooManyObjectsError` after the order is saved.

## Reserving the Stock

`OrderConfirmed` lists each title once, with its total quantity. An event
handler in Order's cluster reacts to it and sends one `ReserveInventory`
command per title. Inventory's command handler does the reservation. Both
handlers go in `bookshelf/handlers.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch13/domain.py:reservation"
```

The `ReserveInventory` command goes in `bookshelf/commands.py`, and the
`items` field of `OrderConfirmed` in `bookshelf/events.py`. In
`bookshelf/models.py`, `Inventory` gets the `reserved_order_ids` field and the
`reserve()` method. `Order` gets `quantities_by_title()`, and `Order.confirm()`
fills `items` on the event it raises. The Full Source below has every change.

The event handler is part of Order's cluster because Order owns
`OrderConfirmed`. It does not change Inventory itself. It hands the change to
Inventory as a command. `reserve_inventory` belongs in the `OrderEventHandler`
from Chapter 6, next to its `on_order_confirmed` notification. Add the method
to that class; do not define a second `OrderEventHandler`. One handler can have
several methods for the same event, and each one runs.

Events can be delivered more than once, so the command handler checks
`reserved_order_ids` first and skips an order it has already reserved for.
Without that check, a redelivered `OrderConfirmed` would reserve the stock
twice. The check works because an order reserves each book once: two lines for
the same book arrive as one command with the summed quantity. The list grows by
one id for every order that reserves the book. The repository loads the list
every time it loads the inventory record.

The stock check and the reservation happen in two transactions. The service
checks the stock it read. The reservation runs later, in its own transaction,
and can still fail: another order can take the last copies in between.
`Inventory.reserve()` checks the stock again and raises `ValidationError`, so
the stock never goes below zero. The order, though, is already saved as
`CONFIRMED`, and no stock is reserved for it. With the `"sync"` settings below,
`domain.process(ConfirmOrder(...))` then raises `TransactionError`. With
asynchronous processing, the reservation fails in the server instead.

A real store has to handle that failure. A common way is a compensating step:
Inventory's command handler catches the error and raises an event such as
`ReservationFailed`. A handler then reacts to that event by cancelling the
order. Chapter 20 builds this kind of compensation with a process manager for a
failed shipment. It does not build compensation for a failed reservation, but
it describes how to add one.

This chapter's domain sets `command_processing` and `event_processing` to
`"sync"`, so the whole chain runs before `domain.process()` returns. With
asynchronous processing, the reservation runs shortly after, in the server.

## Testing the Domain Service

Test both the happy path and the out-of-stock scenario in a new file,
`tests/test_domain_services.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch13/domain.py:tests"
```

Notice that we test the domain service directly, with no command processing
and no repositories. The tests open a domain context because `Order.confirm()`
raises an event. The service takes aggregates as input and changes them in
memory, so it is easy to unit test. The happy-path test also shows that the service leaves the inventory
alone: the stock is still 10 after the order is confirmed.

## What We Built

- An **`OrderFulfillmentService`** domain service that validates
  inventory across aggregates before confirming an order.
- A **`@invariant.pre`** that enforces "all items must be in stock"
  as a cross-aggregate business rule.
- An updated **`ConfirmOrder`** handler that delegates to the service and
  persists only the order.
- An **`OrderConfirmed`** event, an event handler method that turns it into
  one `ReserveInventory` command per title, and an Inventory command handler
  that reserves the stock once per order.
- Tests verifying both success and failure paths.

In the next chapter, we will integrate with an external book supplier
using a subscriber.

## Full Source

??? example "bookshelf.py after chapter 13"

    ```python
    --8<-- "guides/getting-started/tutorial/ch13/domain.py:full"
    ```

## Next

[Chapter 14: Connecting to the Outside World with Subscribers →](14-subscribers.md)
