# Message Enrichment

CQRS ES

Here is how to add metadata, such as the current user or tenant, to every event and command, and how to stamp audit fields on an aggregate before a save. To learn where the metadata is kept, see [Message metadata](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#enrichers-add-metadata-of-your-own).

## Add metadata to every event

Write a function that takes the event and the aggregate that raises it. Return a `dict` of values that JSON can hold. Register the function with `domain.register_event_enricher()`:

```
from protean.utils.globals import g


def get_current_user():
    return g.get("current_user")


def get_current_tenant_id():
    return g.get("tenant_id")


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

You can also register it with the `@domain.event_enricher` decorator:

```
def get_client_ip():
    return g.get("client_ip")


# Decorator registration
@domain.event_enricher
def add_audit_context(event, aggregate):
    return {"ip_address": get_client_ip()}
```

Read request values from Protean's `g`, as the helpers `get_current_user()` and `get_client_ip()` do here. An enricher runs inside `raise_()` for every event, so make no database or network call in it.

Protean calls the enrichers in the order you register them. When two enrichers set the same key, the later one wins:

```
@domain.event_enricher
def add_user(event, aggregate):
    return {"source": "user-enricher", "user_id": "u-123"}


@domain.event_enricher
def add_tenant(event, aggregate):
    return {"source": "tenant-enricher", "tenant_id": "t-456"}


# Result: {"source": "tenant-enricher", "user_id": "u-123", "tenant_id": "t-456"}
```

An enricher also runs for each [fact event](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events). The register_event_enricher reference says what happens when an enricher raises or returns nothing.

## Add metadata to every command

A command enricher takes only the command. Protean calls it inside `domain.process()`, before the handler runs:

```
def get_request_id():
    return g.get("request_id")


@domain.command_enricher
def add_request_context(command):
    return {
        "request_id": get_request_id(),
        "ip_address": get_client_ip(),
    }
```

`domain.register_command_enricher()` registers a function without the decorator.

## Read the metadata

Read the values from the event's `_metadata.extensions`:

```
def show_extensions(user):
    user.register()
    event = user._events[0]
    print(event._metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

The event store saves them with the event, and a message read back holds the same values:

```
from protean.utils.eventing import Message


def round_trip(event):
    message = Message.from_domain_object(event)
    msg_dict = message.to_dict()
    print(msg_dict["metadata"]["extensions"])
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}

    # Deserialize back
    restored = Message.deserialize(msg_dict)
    assert restored.metadata is not None
    print(restored.metadata.extensions)
    # {"user_id": "u-123", "tenant_id": "acme-corp", "ip_address": "10.0.0.1"}
```

## Stamp fields on an aggregate before a save

To set a field such as `updated_by` on the aggregate itself, register an aggregate enricher. It changes the aggregate in place and returns nothing:

```
class Order(Aggregate):
    description: str | None = field(max_length=100, default=None)
    created_by: str | None = field(max_length=50, default=None)
    updated_by: str | None = field(max_length=50, default=None)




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

The enricher runs for every aggregate in the domain that is not event-sourced. This one skips an aggregate without an `updated_by` field.

Put the current user on the domain context before you save:

```
def save_as_alice(order):
    with domain.domain_context(current_user="alice"):
        domain.repository_for(Order).add(order)
```

Set only audit and lifecycle fields here. Change business state and raise events in the aggregate's own methods. The register_aggregate_enricher reference lists the saves that run an enricher and the checks that follow it. [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md) gives a complete audit base class.

______________________________________________________________________

See also

**Related guides:**

- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Trace causal chains in code, HTTP headers, OTEL spans, the Observatory and logs
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): How aggregates raise domain events
- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Command processing via `domain.process()`
