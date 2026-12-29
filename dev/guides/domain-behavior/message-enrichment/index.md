# Message Enrichment

CQRS ES

In event-driven systems, every event and command often needs cross-cutting metadata that has nothing to do with the event's business payload: who performed the action, which tenant it belongs to, the originating IP address, or custom audit context. Without a central mechanism, developers must add this logic to every `raise_()` call, which is repetitive and easy to forget.

**Message enrichment hooks** solve this by letting you register callables on the domain that automatically add custom metadata to every event and command. Protean stores the enriched data in `metadata.extensions`, a dict that is yours to fill. The event store saves it with the rest of the metadata, and it survives serialization round-trips.

## Event Enrichers

An **event enricher** is a callable that receives the event being raised and the aggregate instance, and returns a `dict[str, Any]` of key-value pairs to merge into `metadata.extensions`.

### Registration

Register enrichers with `domain.register_event_enricher()` or the `@domain.event_enricher` decorator. In these examples, helpers such as `get_current_user()` and `get_client_ip()` read request values that your app put on Protean's `g`:

```
# Functional registration
def add_user_context(event, aggregate):
    """Enrich every event with the current user."""
    user = get_current_user()
    return {
        "user_id": user.id if user else "system",
        "tenant_id": get_current_tenant_id(),
    }


domain.register_event_enricher(add_user_context)
```

```
# Decorator registration
@domain.event_enricher
def add_audit_context(event, aggregate):
    return {"ip_address": get_client_ip()}
```

### How It Works

Enrichers run inside `aggregate.raise_()`, **after** the event's full metadata (headers, envelope, domain meta) is constructed but **before** the event is appended to `aggregate._events`. This means:

- Enrichers have access to the **event payload** (e.g., `event.email`)
- Enrichers have access to the **aggregate** (e.g., `aggregate.tenant_id`, `aggregate.id`)
- The event's core metadata (correlation ID, stream, sequence) is already set
- Extensions are included when the event is stored in the event store

### Enricher Signature

```
# fragment
def enricher(event: Event, aggregate: Aggregate) -> dict[str, Any]:
    """Return key-value pairs to merge into metadata.extensions."""
```

| Parameter   | Description                                                          |
| ----------- | -------------------------------------------------------------------- |
| `event`     | The domain event being raised, with its payload fields accessible    |
| `aggregate` | The aggregate instance raising the event                             |
| **Returns** | A `dict[str, Any]` of JSON content merged into `metadata.extensions` |

### Multiple Enrichers

You can register any number of enrichers. They execute in registration order (FIFO), and their results are merged. If two enrichers set the same key, the later one wins:

```
@domain.event_enricher
def add_user(event, aggregate):
    return {"source": "user-enricher", "user_id": "u-123"}


@domain.event_enricher
def add_tenant(event, aggregate):
    return {"source": "tenant-enricher", "tenant_id": "t-456"}


# Result: {"source": "tenant-enricher", "user_id": "u-123", "tenant_id": "t-456"}
```

## Command Enrichers

A **command enricher** works the same way but for commands processed via `domain.process()`. Since commands haven't reached a handler yet, enrichers receive only the command (no aggregate):

```
@domain.command_enricher
def add_request_context(command):
    return {
        "request_id": get_request_id(),
        "ip_address": get_client_ip(),
    }
```

### Enricher Signature

```
# fragment
def enricher(command: Command) -> dict[str, Any]:
    """Return key-value pairs to merge into metadata.extensions."""
```

## Aggregate Pre-Persist Enrichers

Event and command enrichers write to `metadata.extensions`. When you instead need to stamp fields **on the aggregate itself** (audit columns like `updated_by`, or lifecycle timestamps) register an **aggregate enricher**. An aggregate enricher runs in the repository save path, immediately before an aggregate is created or updated. Unlike event and command enrichers, it **mutates the aggregate in place** and does not return a dict:

```
from protean.utils.globals import g


@domain.aggregate_enricher
def stamp_audit(aggregate):
    if not hasattr(aggregate, "updated_by"):  # an aggregate without audit fields
        return
    user = g.get("current_user")
    aggregate.updated_by = user
    if aggregate.created_by is None:  # set once, on create
        aggregate.created_by = user
```

Put the acting user on the context so the enricher can read it:

```
def save_as_alice(order):
    with domain.domain_context(current_user="alice"):
        domain.repository_for(Order).add(order)
```

Aggregate enrichers run in registration order and fire only for aggregates (not child entities). If one raises, the save is aborted.

An aggregate enricher also runs for each row that `QuerySet.update()` saves. It does not run for:

- event-sourced aggregates
- any save or update that passes `apply_hooks=False`
- the framework's internal records: outbox rows and processed-message records

The aggregate's `@invariant.pre` checks do not run on an enricher's writes, because stamping an audit field is not a business change. So a closed aggregate whose pre-invariant rejects changes can still be saved. The `@invariant.post` checks run once after each enricher, and the status-transition rules still apply to a status field it changes. When one of these checks fails, Protean undoes the enricher's writes and aborts the save with a `ValidationError`. The error's `location` names the enricher, for example `aggregate enricher myapp.audit.stamp_audit on Account`. `auto_now` and `auto_now_add` stamping and the `timestamp(on="save")` refresh work the same way, and their `location` names the fields, for example `auto_now stamping of updated_at and timestamp refresh of changed_at on Account`. An enricher that raises has its writes undone too, and its own exception reaches the caller.

Aggregate enrichers never fire for the records Protean saves for itself, such as outbox rows. The example skips an aggregate without `updated_by`, so the same enricher works in a domain where some aggregates have no audit fields.

Keep aggregate enrichers to cross-cutting lifecycle/audit metadata; they are not a hook for business logic or for raising events. For the complete recipe (an abstract audit base with `timestamp(on="create")` and `timestamp(on="save")` fields plus `created_by`/`updated_by`), see [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md).

## Accessing Extensions

After raising an event, extensions are available on the metadata:

```
def show_extensions(user):
    user.register()
    event = user._events[0]
    print(event._metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

Extensions are included in the serialized form and survive round-trips through the event store:

```
from protean.utils.eventing import Message


def round_trip(event):
    message = Message.from_domain_object(event)
    msg_dict = message.to_dict()
    print(msg_dict["metadata"]["extensions"])
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}

    # Deserialize back
    restored = Message.deserialize(msg_dict)
    print(restored.metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

## Edge Cases

| Scenario                                                        | Behavior                                                                        |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| Enricher returns `None`                                         | Treated as no-op, extensions unchanged                                          |
| Enricher returns `{}`                                           | Treated as no-op, extensions unchanged                                          |
| Enricher raises an exception                                    | Exception propagates; event is not appended / command is not processed          |
| Enricher returns a value JSON cannot hold, such as a `datetime` | `raise_()` or `domain.process()` raises `ValidationError` keyed on `extensions` |
| No enrichers registered                                         | `extensions` defaults to `{}`                                                   |
| Legacy messages (pre-enrichment)                                | Deserialize with `extensions: {}`                                               |

## Fact Events

Event enrichers also run on [fact events](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events). Since fact events pass through `raise_()` like any other event, they are enriched automatically.

For a state-stored aggregate, the enricher runs after the repository saves the child entities. This order has two results:

- The save does not store a change that the enricher makes to a child entity. The object holds the new value, and the row holds the old one.
- When the enricher raises and the caller catches the error inside a Unit of Work that commits, the child entities stay stored and no fact event is stored. The next `add()` of the same object that succeeds raises the fact event.

## Best Practices

1. **Keep enrichers fast**: They run synchronously inside `raise_()` for every event. Avoid I/O calls; prefer reading from thread-local context (like Flask's `g` or Protean's `g`).
1. **Use enrichers for cross-cutting concerns only**: User context, tenant ID, request tracing, audit metadata. Don't use them for business logic that belongs in the aggregate or event itself.
1. **Use `metadata.extensions` for querying**: The Outbox and event store persist extensions, making them available for filtering and correlation in downstream processing.
1. **Combine with [message tracing](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)**: Enrichers complement correlation and causation IDs. Use correlation_id for causal chains and extensions for contextual metadata (who, where, why).

______________________________________________________________________

See also

**Related guides:**

- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Trace causal chains in code, HTTP headers, OTEL spans, the Observatory and logs
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How aggregates raise domain events
- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Command processing via `domain.process()`
