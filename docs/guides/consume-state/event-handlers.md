# Event Handlers

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to write the class that reacts to an [event](../domain-definition/events.md)
after an aggregate changes. To learn what an event handler is responsible for, and how it
differs from a projector, a subscriber and a query handler, see
[Event Handlers](../../concepts/building-blocks/event-handlers.md).

## Define an event handler {#defining-an-event-handler}

Subclass `EventHandler`, and name the aggregate that raises the event in `part_of`. Write
a method for the event, and decorate it with `@handle`. To change another aggregate, issue
a command from the method. Here an `Order` ships, and the stock in `Inventory` goes down:

```python hl_lines="45-46 69-75 84-85 87"
--8<-- "guides/consume-state/001/domain.py:full"
```

1. `Order` raises `OrderShipped` when the order ships.

2. The handler is part of `Order`, the aggregate that owns `OrderShipped`. It issues a
`ReduceStock` command, and the command handler of `Inventory` does the write. This example
sets `command_processing` to `"sync"`, so the command runs inside the event handler's
Unit of Work and commits with it. With async command processing, the command runs later in
its own transaction.

3. The command carries the order id from the event. The same `OrderShipped` can arrive
twice. `Inventory` records the order ids it has applied, and the command handler returns
without changes when it finds this one.

4. The command handler calls the aggregate's `reduce_stock()` method.

Ship an order, and the stock goes down by the quantity of the order:

```shell hl_lines="21"
In [1]: order = Order(book_id="book-1", quantity=10, total_amount=100)

In [2]: domain.repository_for(Order).add(order)
Out[2]: <Order: Order object (order_id: 635014d2-0471-49d9-bcdc-cc7f180d166f)>

In [3]: inventory = Inventory(book_id="book-1", in_stock=100)

In [4]: domain.repository_for(Inventory).add(inventory)
Out[4]: <Inventory: Inventory object (inventory_id: 79380336-c485-463a-af8d-6508e28eed13)>

In [5]: order.ship_order()

In [6]: domain.repository_for(Order).add(order)
Out[6]: <Order: Order object (order_id: 635014d2-0471-49d9-bcdc-cc7f180d166f)>

In [7]: stock = domain.repository_for(Inventory).get(inventory.inventory_id)

In [8]: stock.to_dict()
Out[8]: {
 'inventory_id': '79380336-c485-463a-af8d-6508e28eed13',
 'book_id': 'book-1',
 'in_stock': 90,
 'applied_order_ids': ['635014d2-0471-49d9-bcdc-cc7f180d166f'],
 '_version': 1
 }
```

When one event starts several steps that depend on each other, use a
[process manager](process-managers.md).

The [`EventHandler` reference][protean.EventHandler] lists every class keyword.

## Handle events with `@handle` {#the-handle-decorator}

Import `handle` from `protean`:

```python
--8<-- "guides/consume-state/event-handlers/001/domain.py:import-handle"
```

Pass one event class to each `@handle`. To react to several event types, write one method
for each:

```python
--8<-- "guides/consume-state/event-handlers/001/domain.py:multiple-handlers"
```

Several methods can also handle the same event. Write each one so that it does not depend
on the others, because their order is not guaranteed. Put two steps that must run in order
in one method.
[Methods that handle the same event](../../concepts/building-blocks/event-handlers.md#sibling-methods)
states what happens when one of them fails.

Save data and call an external system in two separate methods.
[Calling External Systems from Handlers](../../patterns/calling-external-systems-from-handlers.md)
shows how to split them.

### Handle every event with `$any`

To handle every event on the stream with one method, such as for an audit trail, pass
`"$any"` to `@handle`:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:audit"
```

When the class also has a method for a specific event, that event goes to its own method
only. A second `$any` method in one class makes `domain.init()` raise
`IncorrectUsageError`.

## Make the handler safe to run twice

The same event can reach a handler more than once. Check the state before you change it,
and return when the change is already there. Set a value where you can, and avoid adding
to one.
[Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md) shows each
technique.

## Choose the stream to read {#configuration-options}

Set `part_of` to the aggregate that raises the events. The handler then reads that
aggregate's [stream category](../../concepts/async-processing/stream-categories.md).

### Read another stream category {#stream-category}

Set `stream_category` to read a stream that several aggregates share.
[Explicit Stream Categories](../../concepts/async-processing/stream-categories.md#explicit-stream-categories)
shows an example.

To change one aggregate when another one raises an event, keep the handler with the
aggregate that raises the event, and issue a command. `protean check` reports a handler
that reads another aggregate's events as `EVENT_HANDLER_FOREIGN_EVENT`.

### React only to events from one origin stream

Set `source_stream` to handle an event only when a message from that stream category caused
it. It applies when the handler reads from the event store:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:source-stream"
```

## Set the subscription options {#subscription-options}

Set `subscription_type`, `subscription_profile` and `subscription_config` to control how
the [Protean server](../../concepts/async-processing/index.md) reads the messages:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:subscription-config"
```

A stream subscription reads what the
[outbox](../server/outbox.md) publishes, so turn the outbox on:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:outbox"
```

[Server Configuration](../../reference/server/configuration.md) lists the profiles and the
keys of `subscription_config`.

To handle the events that share one value in order, set
[`sequential_by`](../../reference/server/sequential-by.md).

### Send failed messages to a dead letter queue

Set `max_retries` and `enable_dlq` on a stream subscription. Protean moves a message to
the dead letter queue after `max_retries` attempts, the first included:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:dlq"
```

With `enable_dlq` set to `False`, Protean drops the message. A partitioned stream
[halts](../../reference/server/sequential-by.md#how-the-consumer-enforces-ordering) in both
cases.

An event store subscription has no dead letter stream. It records the position of each
failed message and retries it later.
[Dead Letter Queues](../server/dead-letter-queues.md) shows how to inspect, replay and
purge the failed messages of both types.

## Retry transient failures {#transient-failure-retries}

Set `retries` to run a handler again after an error such as a dropped connection or a
timeout. These retries happen inside the handler, before the subscription counts a failed
attempt:

```python
--8<-- "guides/consume-state/event-handlers/002/domain.py:transient-retries"
```

[Transient retry](../server/error-handling.md#transient-retry) states which exceptions
Protean retries, what each attempt rolls back, and how to turn the retry on for the whole
domain.

## Handle an error {#error-handling}

Define a `handle_error` class method. The server calls it with the exception and the
message:

```python
--8<-- "guides/consume-state/event-handlers/003/domain.py:handle-error"
```

Use `handle_error` to log the failure or to notify someone.
[Custom error handling](../server/error-handling.md#custom-error-handling) states what
happens to the message afterwards.

---

!!! seealso "See also"
    **Concept overview:** [Event Handlers](../../concepts/building-blocks/event-handlers.md): How event handlers consume and react to domain events.

    **Related guides:**

    - [Subscribers](./subscribers.md): For consuming messages from *external* brokers instead of the internal event store.
    - [Projectors](./projectors.md): For maintaining read-optimized projections from domain events.

    **Patterns:**

    - [Calling External Systems from Handlers](../../patterns/calling-external-systems-from-handlers.md): Splitting a method that persists from one that calls an external system, and the recipe for syncing several facets of one aggregate from one external snapshot.
    - [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md): Ensuring handlers produce correct results even with duplicate delivery.
    - [Thin Handlers, Rich Domain](../../patterns/thin-handlers-rich-domain.md): Keeping handlers thin by delegating to domain logic.
    - [Testing Event-Driven Flows](../../patterns/testing-event-driven-flows.md): Strategies for testing event handlers with pytest.
