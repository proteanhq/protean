# Eventing internals

Message envelope and metadata classes for the event transport layer. These
classes define how domain events and commands are serialized, routed, and
traced through the system.

A `Message` converts to and from a CloudEvent. The
[CloudEvents guide](../../guides/consume-state/cloudevents.md) shows how to use both
methods, and [Message IDs](../domain-elements/element-bases.md#message-ids) lists the
forms of `metadata.headers.id`.

::: protean.utils.eventing.Message
    options:
      members:
        - to_cloudevent
        - from_cloudevent

---

::: protean.utils.eventing.MessageEnvelope
    options:
      inherited_members: false

---

::: protean.utils.eventing.Metadata
    options:
      inherited_members: false

An event or a command rebuilt from a stored message keeps its stored `origin_stream`,
`correlation_id` and `causation_id`, also when a stored value is empty.

`_metadata.event_store` holds the `position` and the `global_position` of a message read
from the event store. It is `None` on a new message.

This metadata belongs to an event of an event-sourced `User` aggregate:

```json
{
    "headers": {
        "id": "test::user-411b2ceb-9513-45d7-9e03-bbc0846fae93-0",
        "time": "2024-08-16T15:30:27.977101+00:00",
        "type": "Test.UserLoggedIn.v1",
        "stream": "test::user-411b2ceb-9513-45d7-9e03-bbc0846fae93",
        "traceparent": null,
        "idempotency_key": null,
        "deadline": null
    },
    "envelope": {
        "specversion": "1.0",
        "checksum": "<SHA-256 hex digest of the event payload>"
    },
    "domain": {
        "fqn": "tests.event.test_event_metadata.UserLoggedIn",
        "kind": "EVENT",
        "origin_stream": null,
        "stream_category": "test::user",
        "version": 1,
        "sequence_id": "0",
        "asynchronous": true,
        "expected_version": null,
        "priority": 0,
        "correlation_id": "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6",
        "causation_id": "5d2e8f1a-3c4b-4a6e-9f7d-1b2c3d4e5f60"
    },
    "event_store": null,
    "extensions": {}
}
```

---

::: protean.utils.eventing.MessageHeaders
    options:
      inherited_members: false

[Correlation and causation IDs](../../guides/observability/correlation-and-causation.md)
shows how Protean fills `correlation_id` and `causation_id`, two attributes of
`DomainMeta`:

::: protean.utils.eventing.DomainMeta
    options:
      inherited_members: false
