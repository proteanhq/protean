# CloudEvents Interoperability

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to send an event to another system as a
[CloudEvent](https://cloudevents.io/), and how to read a CloudEvent that another system
sends. To learn how events cross the boundary of a domain, see
[Events](../../concepts/building-blocks/events.md#events-help-preserve-context-boundaries).

## Create a CloudEvent {#producing-cloudevents}

Create a `Message` from the event, and call `to_cloudevent()`:

```python
--8<-- "guides/consume-state/cloudevents/001/domain.py:produce"
```

The result is a dict in the CloudEvents v1.0 JSON format:

```json
{
    "specversion": "1.0",
    "id": "myapp::order-abc123-0.1",
    "type": "MyApp.OrderPlaced.v1",
    "source": "https://orders.example.com",
    "time": "2026-03-02T10:30:00+00:00",
    "subject": "abc123",
    "datacontenttype": "application/json",
    "proteankind": "EVENT",
    "proteanchecksum": "sha256...",
    "sequence": "0.1",
    "proteansequencetype": "DotNotation",
    "data": {
        "order_id": "abc123",
        "customer_id": "cust-456",
        "total": 99.99
    }
}
```

Protean leaves out an attribute that has no value. This event was raised outside a command
handler, so it has no `proteancorrelationid` and no `proteancausationid`.

The [`to_cloudevent` reference][protean.utils.eventing.Message.to_cloudevent] lists every
attribute and the metadata it comes from. To add an attribute of your own,
[write a message enricher](../domain-behavior/message-enrichment.md).

## Set the source of your events {#configuring-source}

Set `source_uri` in the domain configuration. Other systems use it to tell which service
sent an event:

```toml title="domain.toml"
--8<-- "guides/consume-state/cloudevents/source.toml"
```

[`source_uri`](../../reference/configuration/index.md#source_uri) states the value that
Protean uses without this setting.

## Read a CloudEvent {#consuming-cloudevents}

Parse the JSON body, and pass the dict to `Message.from_cloudevent()`:

```python
--8<-- "guides/consume-state/cloudevents/001/domain.py:consume"
```

A CloudEvent without `specversion`, `id`, `type` or `source` raises `ValueError`, and so
does a `specversion` other than `"1.0"`. The
[`from_cloudevent` reference][protean.utils.eventing.Message.from_cloudevent] states where
each attribute goes in the message.

### Read an event from another system {#external-events}

Read the payload from `message.data`, and the source and subject from
`message.metadata.extensions`. Then issue a command of your own domain:

```python
# fragment
--8<-- "guides/consume-state/cloudevents/002/domain.py:subscriber"
```

### Rebuild a Protean event {#protean-to-protean-round-trip}

When the event class is registered in your domain under the same type string, call
`to_domain_object()` to get the event:

```python
--8<-- "guides/consume-state/cloudevents/001/domain.py:to-domain-object"
```

## Check that nothing is lost {#round-tripping}

Convert an event to a CloudEvent and back, and compare the two messages:

```python
--8<-- "guides/consume-state/cloudevents/001/domain.py:round-trip"
```

When you call `to_cloudevent()` on a message you received, Protean sets `source` again and
leaves out `subject`. [`source_uri`](../../reference/configuration/index.md#source_uri)
lists the values that `source` can take. The original values are in the `ce_source` and
`ce_subject` keys of `message.metadata.extensions`.

---

!!! note "Related"
    - [Correlation and Causation IDs](../observability/correlation-and-causation.md): How `correlation_id` and
      `causation_id` flow through causal chains.
    - [Message Enrichment](../domain-behavior/message-enrichment.md): How to attach custom
      metadata to events and commands.
    - [Consuming Events from Other Domains](../../patterns/consuming-events-from-other-domains.md):
      The subscriber / anti-corruption layer pattern.
    - [CloudEvents as a Boundary Contract](../../patterns/cloudevents-interoperability.md):
      When and why to use CloudEvents at system boundaries.
