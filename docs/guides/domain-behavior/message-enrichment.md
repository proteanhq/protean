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

You can also register it with the `@domain.event_enricher` decorator:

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

## Stamp fields on an aggregate before a save {#aggregate-pre-persist-enrichers}

To set a field such as `updated_by` on the aggregate itself, register an aggregate
enricher. It changes the aggregate in place and returns nothing:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:order"


--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:stamp_audit"
```

The enricher runs for every aggregate in the domain that is not event-sourced. This
one skips an aggregate without an `updated_by` field.

Put the current user on the domain context before you save:

```python
--8<-- "guides/domain-behavior/message-enrichment/003/domain.py:save_as"
```

Set only audit and lifecycle fields here. Change business state and raise events in
the aggregate's own methods. The
[`register_aggregate_enricher` reference][protean.domain.Domain.register_aggregate_enricher]
lists the saves that run an enricher and the checks that follow it.
[Track Audit and Lifecycle Fields](../../patterns/track-audit-fields.md) gives a
complete audit base class.

---

!!! seealso "See also"
    **Related guides:**

    - [Correlation and Causation IDs](../observability/correlation-and-causation.md): Trace causal chains in code, HTTP headers, OTEL spans, the Observatory and logs
    - [Raising Events](raising-events.md): How aggregates raise domain events
    - [Commands](../../guides/change-state/commands.md): Command processing via `domain.process()`
