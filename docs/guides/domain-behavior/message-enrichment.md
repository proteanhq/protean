# Message Enrichment

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to add metadata, such as the current user or tenant, to every event and
command, and how to stamp audit fields on an aggregate before a save. To learn
where the metadata is kept, see
[Message metadata](../../concepts/building-blocks/events.md#enrichers-add-metadata-of-your-own).

## Add metadata to every event {#registration}

Write a function that takes the event and the aggregate that raises it. Return a
`dict` of values that JSON can hold. Register the function with
`domain.register_event_enricher()`:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:functional"
```

Use this method for an enricher that you define in a separate module or register
conditionally. In the module that creates the domain, you can use the
`@domain.event_enricher` decorator:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:decorator"
```

Read request values from Protean's `g`, as the helpers `get_current_user()` and
`get_client_ip()` do here. An enricher runs inside `raise_()` for every event, so
make no database or network call in it.

Protean calls the enrichers in the order you register them. When two enrichers set
the same key, the later one wins:

```python
--8<-- "guides/domain-behavior/message-enrichment/002/domain.py:fifo"
```

An enricher also runs for each [fact event](../domain-definition/events.md#fact-events).
The [`register_event_enricher` reference][protean.domain.Domain.register_event_enricher]
says what happens when an enricher raises or returns nothing.

## Add metadata to every command

A command enricher takes only the command. Protean calls it inside
`domain.process()`, before the handler runs:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:command"
```

`domain.register_command_enricher()` registers a function without the decorator.

## Read the metadata {#accessing-extensions}

Read the values from the event's `_metadata.extensions`:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:extensions"
```

The event store saves them with the event, and a message read back holds the same
values:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:round_trip"
```

### Use the metadata in a handler

A handler reads the values from `g.message_in_context`, the message it is handling.
In this domain, two event enrichers add `tenant_id`, `user_id` and `request_id`:

```python
--8<-- "guides/domain-behavior/message-enrichment/004/domain.py:setup"
```

This handler belongs to `Inventory` and handles an `Order` event, so it sets
`stream_category` to the order stream:

```python
--8<-- "guides/domain-behavior/message-enrichment/004/domain.py:handler"
```

This projector records who placed each order:

```python
--8<-- "guides/domain-behavior/message-enrichment/004/domain.py:projector"
```

Protean can deliver an event more than once. A repeated `OrderPlaced` makes this handler
reserve the stock again, and makes this projector raise `ValidationError` because the
record exists. [Idempotent Event Handlers](../../patterns/idempotent-event-handlers.md)
shows how to make a handler safe to run again.

## Test an enricher

Set the values on the domain context, raise an event, and read its extensions:

```python
--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:user"


--8<-- "guides/domain-behavior/message-enrichment/001/domain.py:test"
```

## Stamp fields on an aggregate before a save {#aggregate-pre-persist-enrichers}

This example keeps four audit fields on an aggregate: when it was created and last
saved, and which user did each. [Track Audit and Lifecycle
Fields](../../patterns/track-audit-fields.md) gives the reasons for this design.

### Declare the audit fields on a base class

Put the fields on an abstract aggregate, and inherit it in each aggregate that needs
them:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:base"
```

Protean sets both timestamps from the domain clock when it builds the article. Each
save that writes a change sets `updated_at` to the clock time again, and `created_at`
keeps its first value.
A repository load keeps the stored values.

### Register an aggregate enricher

An aggregate enricher sets the two user fields. It changes the aggregate in place and
returns nothing:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:enricher"
```

The enricher sets `created_by` only when the aggregate is new. A later update never
changes it, even when the create ran with no user. Each save
that writes a change sets `updated_by`.

The enricher runs for every aggregate in the domain that is not event-sourced. This
one skips an aggregate without an `updated_by` field. It never runs for the records
that Protean saves for itself, such as outbox rows.

Set only audit and lifecycle fields here. Change business state and raise events in
the aggregate's own methods. The
[`register_aggregate_enricher` reference][protean.domain.Domain.register_aggregate_enricher]
lists the saves that run an enricher and the checks that follow it.

### Put the current user on the context

The enricher reads `current_user` from the domain context. Set it where a request
enters your application, such as an HTTP middleware, a command-line entry point or a
worker:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:supply"
```

### Check a create and an update

Create the article as one user and update it as another. The comments give the values
to expect:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:round_trip"
```

---

!!! seealso "See also"
    **Related guides:**

    - [Correlation and Causation IDs](../observability/correlation-and-causation.md): Trace causal chains in code, HTTP headers, OTEL spans, the Observatory and logs
    - [Raising Events](raising-events.md): How aggregates raise domain events
    - [Commands](../../guides/change-state/commands.md): Command processing via `domain.process()`
