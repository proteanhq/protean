# Subscribers

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to write the class that receives messages from a broker, such as payment
updates from another system. To learn what a subscriber is responsible for, see
[Subscribers](../../concepts/building-blocks/subscribers.md). To react to an event of your
own domain, [write an event handler](./event-handlers.md).

## Define a subscriber {#defining-a-subscriber}

Subclass `Subscriber`, and name the broker stream in `stream`. Write a `__call__` method
that takes the payload:

```python hl_lines="25-34"
--8<-- "guides/consume-state/003/domain.py:full"
```

1. The subscriber reads the `payment_gateway` stream of the default broker.

2. The payload is a `dict`. The external system decides its structure.

3. The subscriber loads the aggregate, calls its method, and saves it.

The [`Subscriber` reference][protean.Subscriber] lists every class keyword.

## Read from another broker

Configure the broker, and name it in `broker`:

```python
--8<-- "guides/consume-state/subscribers/001/domain.py:config"
--8<-- "guides/consume-state/subscribers/001/domain.py:broker"
```

A name that is not configured makes `domain.init()` raise `ConfigurationError`.
[Brokers](../../reference/adapters/broker/index.md) shows how to configure each broker.

## Check the payload {#payload-validation}

Check the fields and their types before you use them. In Python, `bool` is a subclass of
`int`, so refuse `True` and `False` before you check for a number:

```python
--8<-- "guides/consume-state/subscribers/003/domain.py:command"
--8<-- "guides/consume-state/subscribers/003/domain.py:subscriber"
```

## Skip a message that arrives twice {#idempotent-optional-default-false}

Set `idempotent=True`. Protean then records each message it processed, and skips the
message when it arrives again:

```python
--8<-- "guides/consume-state/subscribers/005/domain.py:shipment"
--8<-- "guides/consume-state/subscribers/005/domain.py:subscriber"
```

1. Check that the payload carries an id at `metadata.headers.id`. Every event that Protean
   publishes to a broker has one. A payload without an id fails.
2. Set `database` to the database that the subscriber writes to. Leave it out when that is
   the `default` database.
3. Create the table that holds the records. Run `protean db setup`, or `protean db migrate`
   and `protean db upgrade` on a database under
   [schema migrations](../compose-a-domain/schema-migrations.md). Do this before you deploy
   the subscriber, because the first message fails without the table.
4. Run [`protean idempotency cleanup`](../../reference/cli/data/idempotency.md) on a
   schedule to delete old records.

Write any HTTP call and any command handler that the subscriber uses so that it can run
twice. [Subscribers can skip a message that arrives twice](../../concepts/building-blocks/subscribers.md#repeated-messages)
states what a rollback covers.

### Skip a repeated command

An idempotent subscriber cannot run a synchronous command that saves an event-sourced
aggregate when the event store commits on its own connection, as Message DB does.
`protean check` reports it as
[`ES_APPEND_MIXED_WITH_DATABASE_WRITE`](../../reference/fitness-functions.md#es-append-mixed-with-database-write).
Leave out `idempotent=True`, and pass an `idempotency_key` with the command:

```python
# fragment
class PaymentSubscriber(Subscriber, stream="payments"):
    def __call__(self, payload: dict) -> None:
        message_id = payload["metadata"]["headers"]["id"]
        current_domain.process(
            Deposit(account_id=payload["account_id"], amount=payload["amount"]),
            idempotency_key=f"PaymentSubscriber:{message_id}",
        )
```

Put the subscriber's name in the key. Two subscribers of one stream then use different
keys. The key needs the Redis idempotency store, which
[Commands](../change-state/commands.md#idempotency) shows how to set up.

## Choose when messages are processed {#processing-modes}

In production, keep the default and run the server:

```toml
# domain.toml
message_processing = "async"
```

```bash
protean server
```

In development and tests, run each subscriber inside the call to `publish()`:

```toml
# domain.toml
message_processing = "sync"
```

Inside a Unit of Work, the subscribers run when it commits.
[Processing modes](../../concepts/building-blocks/subscribers.md#processing-modes) states
what happens when one of them raises.

[Subscriptions](../../concepts/async-processing/subscriptions.md) explains how the server
reads from a broker.

## Handle an error {#error-handling}

Define a `handle_error` class method. The server calls it with the exception and the
payload:

```python
--8<-- "guides/consume-state/subscribers/002/domain.py:handle-error"
```

Use `handle_error` to log the failure or to notify someone.
[Custom error handling](../server/error-handling.md#custom-error-handling) states what
happens to the message afterwards.

With `message_processing = "sync"`, Protean does not call `handle_error`. Catch the
exception around `publish()`. When you publish inside a Unit of Work, catch it around the
whole `with UnitOfWork()` block.
[Processing modes](../../concepts/building-blocks/subscribers.md#processing-modes) states
which exceptions leave the block.

## Read the message id {#accessing-message-context}

Read `g.message_in_context` to get the id and the stream of the message. Here the
subscriber keeps its own list of the messages it processed:

```python
--8<-- "guides/consume-state/subscribers/004/domain.py:imports"
--8<-- "guides/consume-state/subscribers/004/domain.py:elements"
--8<-- "guides/consume-state/subscribers/004/domain.py:subscriber"
```

The server sets this value. With `message_processing = "sync"`, Protean does not set it.
The [`Subscriber` rules](../../reference/domain-elements/element-bases.md#subscriber) list
its attributes.

A command that the subscriber sends with `domain.process()` takes this message id as its
`causation_id`.
[Correlation and Causation IDs](../observability/correlation-and-causation.md#service-boundary-handling)
shows how to trace a message across services.

## Put the steps together {#complete-example}

Here two subscribers process messages from a payment gateway and a shipping provider:

```python hl_lines="27-50 53-66"
--8<-- "guides/consume-state/004/domain.py:full"
```

1. `PaymentWebhookSubscriber` reads the `payment_gateway` stream.

2. `__call__` takes the order id and the status from the payload, and updates the order.

3. The server calls `handle_error` when `__call__` raises.

4. `ShippingUpdateSubscriber` reads its own stream, `shipping_updates`.

---

!!! seealso "See also"
    **Concept overview:** [Subscribers](../../concepts/building-blocks/subscribers.md): Anti-corruption layer for external message consumption.

    **Patterns:**

    - [Consuming Events from Other Domains](../../patterns/consuming-events-from-other-domains.md): Patterns for integrating with external bounded contexts.
    - [Connecting Concepts Across Domains](../../patterns/connect-concepts-across-domains.md): Bridging domain boundaries with shared concepts.
