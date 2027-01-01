# Eventing internals

Message envelope and metadata classes for the event transport layer. These classes define how domain events and commands are serialized, routed, and traced through the system.

A `Message` converts to and from a CloudEvent. The [CloudEvents guide](https://docs.proteanhq.com/dev/guides/consume-state/cloudevents/index.md) shows how to use both methods, and [Message IDs](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#message-ids) lists the forms of `metadata.headers.id`.

## Message

Bases: `Element`, `BaseModel`, `OptionsMixin`

A command or event as stored and transported, with its data and metadata.

### to_cloudevent

```
to_cloudevent() -> dict[str, Any]
```

Serialize this message as a CloudEvents v1.0 JSON object.

**Required attributes** (always present):

| CE Attribute  | Derived from                              |
| ------------- | ----------------------------------------- |
| `specversion` | Literal `"1.0"`                           |
| `id`          | `metadata.headers.id`                     |
| `type`        | `metadata.headers.type`                   |
| `source`      | The active domain, or the stream category |

While a domain context is active, `source` is the domain's `source_uri` setting. When the setting is empty, `source` is `urn:protean:<domain>` with the normalized domain name, such as `my_app` for `My App`. Without an active context, `<domain>` is the text before the first `::` in the message's stream category. A category with no `::` is used whole. `<domain>` is `unknown` when the message has no stream category, or has one that starts with `::`.

**Optional attributes** (included when available):

| CE Attribute      | Derived from                         |
| ----------------- | ------------------------------------ |
| `time`            | `metadata.headers.time` (RFC 3339)   |
| `subject`         | Aggregate ID parsed from stream name |
| `datacontenttype` | Literal `"application/json"`         |

**Protean extensions** (`protean`-namespaced):

| CE Extension           | Derived from                                                                                                                                                                            |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `traceparent`          | `metadata.headers.traceparent` (W3C)                                                                                                                                                    |
| `sequence`             | `metadata.domain.sequence_id`                                                                                                                                                           |
| `proteansequencetype`  | `"DotNotation"` when the sequence holds a dot, else `"Integer"`. An event of an event-sourced aggregate has an integer sequence, and an event of any other aggregate has one with a dot |
| `proteancorrelationid` | `metadata.domain.correlation_id`                                                                                                                                                        |
| `proteancausationid`   | `metadata.domain.causation_id`                                                                                                                                                          |
| `proteanchecksum`      | `metadata.envelope.checksum`                                                                                                                                                            |
| `proteankind`          | `metadata.domain.kind`                                                                                                                                                                  |

User-supplied extensions from `metadata.extensions` (populated via event/command enrichers) are merged into the top level. Keys that start with `_` are left out.

| RETURNS          | DESCRIPTION                                            |
| ---------------- | ------------------------------------------------------ |
| `dict[str, Any]` | A dict conforming to the CloudEvents v1.0 JSON format. |
| `dict[str, Any]` | Keys with None values are omitted.                     |

Example::

```
message = Message.from_domain_object(event)
ce = message.to_cloudevent()
# {
#     "specversion": "1.0",
#     "id": "myapp::order-abc123-1",
#     "type": "MyApp.OrderPlaced.v1",
#     "source": "https://orders.example.com",
#     "time": "2026-03-02T10:30:00+00:00",
#     "subject": "abc123",
#     "datacontenttype": "application/json",
#     "proteankind": "EVENT",
#     "data": {"order_id": "abc123", ...},
# }
```

The [CloudEvents v1.0.2 specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md) defines each attribute.

Source code in `src/protean/utils/eventing.py`

```
def to_cloudevent(self) -> dict[str, Any]:
    """Serialize this message as a CloudEvents v1.0 JSON object.

    **Required attributes** (always present):

    | CE Attribute | Derived from |
    |---|---|
    | ``specversion`` | Literal ``"1.0"`` |
    | ``id`` | ``metadata.headers.id`` |
    | ``type`` | ``metadata.headers.type`` |
    | ``source`` | The active domain, or the stream category |

    While a domain context is active, ``source`` is the domain's
    ``source_uri`` setting. When the setting is empty, ``source`` is
    ``urn:protean:<domain>`` with the normalized domain name, such as
    ``my_app`` for ``My App``. Without an active context, ``<domain>`` is
    the text before the first ``::`` in the message's stream category. A
    category with no ``::`` is used whole. ``<domain>`` is ``unknown`` when
    the message has no stream category, or has one that starts with ``::``.

    **Optional attributes** (included when available):

    | CE Attribute | Derived from |
    |---|---|
    | ``time`` | ``metadata.headers.time`` (RFC 3339) |
    | ``subject`` | Aggregate ID parsed from stream name |
    | ``datacontenttype`` | Literal ``"application/json"`` |

    **Protean extensions** (``protean``-namespaced):

    | CE Extension | Derived from |
    |---|---|
    | ``traceparent`` | ``metadata.headers.traceparent`` (W3C) |
    | ``sequence`` | ``metadata.domain.sequence_id`` |
    | ``proteansequencetype`` | ``"DotNotation"`` when the sequence holds a dot, else ``"Integer"``. An event of an event-sourced aggregate has an integer sequence, and an event of any other aggregate has one with a dot |
    | ``proteancorrelationid`` | ``metadata.domain.correlation_id`` |
    | ``proteancausationid`` | ``metadata.domain.causation_id`` |
    | ``proteanchecksum`` | ``metadata.envelope.checksum`` |
    | ``proteankind`` | ``metadata.domain.kind`` |

    User-supplied extensions from ``metadata.extensions`` (populated
    via event/command enrichers) are merged into the top level. Keys
    that start with ``_`` are left out.

    Returns:
        A dict conforming to the CloudEvents v1.0 JSON format.
        Keys with ``None`` values are omitted.

    Example::

        message = Message.from_domain_object(event)
        ce = message.to_cloudevent()
        # {
        #     "specversion": "1.0",
        #     "id": "myapp::order-abc123-1",
        #     "type": "MyApp.OrderPlaced.v1",
        #     "source": "https://orders.example.com",
        #     "time": "2026-03-02T10:30:00+00:00",
        #     "subject": "abc123",
        #     "datacontenttype": "application/json",
        #     "proteankind": "EVENT",
        #     "data": {"order_id": "abc123", ...},
        # }

    The [CloudEvents v1.0.2 specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md)
    defines each attribute.
    """
    assert self.metadata is not None, "Message must have metadata"

    headers = self.metadata.headers

    ce: dict[str, Any] = {
        "specversion": "1.0",
        "id": headers.id if headers else None,
        "type": headers.type if headers else None,
        "source": self._derive_source(),
    }

    if headers and headers.time:
        ce["time"] = headers.time.isoformat()
    subject = self._extract_subject()
    if subject:
        ce["subject"] = subject
    ce["datacontenttype"] = "application/json"

    ce["data"] = self.data

    ce.update(self._cloudevent_extensions(self.metadata))

    return {k: v for k, v in ce.items() if v is not None}
```

### from_cloudevent

```
from_cloudevent(cloudevent: dict[str, Any]) -> Message
```

Build a `Message` from a CloudEvents v1.0 JSON object.

The method accepts any valid CloudEvents v1.0 structured-mode JSON object and maps its attributes into Protean's metadata.

**Required attributes**:

| CE Attribute  | Protean Destination                      |
| ------------- | ---------------------------------------- |
| `specversion` | `envelope.specversion` (must be `"1.0"`) |
| `id`          | `headers.id`                             |
| `type`        | `headers.type`                           |
| `source`      | `extensions["ce_source"]`                |

**Optional attributes**:

| CE Attribute      | Protean Destination                              |
| ----------------- | ------------------------------------------------ |
| `time`            | `headers.time`                                   |
| `subject`         | `extensions["ce_subject"]`                       |
| `datacontenttype` | `extensions["ce_datacontenttype"]` (if not JSON) |
| `dataschema`      | `extensions["ce_dataschema"]`                    |

**Protean extensions**:

| CE Extension           | Protean Destination                                                        |
| ---------------------- | -------------------------------------------------------------------------- |
| `traceparent`          | `headers.traceparent`                                                      |
| `proteancorrelationid` | `domain.correlation_id`                                                    |
| `proteancausationid`   | `domain.causation_id`                                                      |
| `proteanchecksum`      | `envelope.checksum`. Without it, Protean computes the checksum from `data` |
| `proteankind`          | `domain.kind`, which is `"EVENT"` without it                               |
| `sequence`             | `domain.sequence_id`                                                       |

All other CloudEvents extension attributes are preserved in `metadata.extensions`.

| PARAMETER    | DESCRIPTION                                                                                                 |
| ------------ | ----------------------------------------------------------------------------------------------------------- |
| `cloudevent` | A dict conforming to the CloudEvents v1.0 JSON format (structured content mode). **TYPE:** `dict[str, Any]` |

| RETURNS   | DESCRIPTION                                              |
| --------- | -------------------------------------------------------- |
| `Message` | A Message ready for dispatch, persistence, or conversion |
| `Message` | to a domain object via to_domain_object().               |

| RAISES            | DESCRIPTION                                                                              |
| ----------------- | ---------------------------------------------------------------------------------------- |
| `ValueError`      | If required CloudEvents attributes are missing or specversion is not "1.0".              |
| `ValidationError` | An extension attribute holds a value JSON cannot hold, such as a datetime, bytes or NaN. |

Example, consuming an external CloudEvent in a subscriber::

```
class OrderEventsSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        message = Message.from_cloudevent(payload)
        # Access data
        order_id = message.data["order_id"]
```

Example, round-tripping a Protean CloudEvent::

```
original = Message.from_domain_object(event)
ce = original.to_cloudevent()
restored = Message.from_cloudevent(ce)
domain_event = restored.to_domain_object()
```

The [CloudEvents v1.0.2 specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md) defines each attribute.

Source code in `src/protean/utils/eventing.py`

```
@classmethod
def from_cloudevent(cls, cloudevent: dict[str, Any]) -> "Message":
    """Build a ``Message`` from a CloudEvents v1.0 JSON object.

    The method accepts any valid CloudEvents v1.0 structured-mode JSON object and
    maps its attributes into Protean's metadata.

    **Required attributes**:

    | CE Attribute | Protean Destination |
    |---|---|
    | ``specversion`` | ``envelope.specversion`` (must be ``"1.0"``) |
    | ``id`` | ``headers.id`` |
    | ``type`` | ``headers.type`` |
    | ``source`` | ``extensions["ce_source"]`` |

    **Optional attributes**:

    | CE Attribute | Protean Destination |
    |---|---|
    | ``time`` | ``headers.time`` |
    | ``subject`` | ``extensions["ce_subject"]`` |
    | ``datacontenttype`` | ``extensions["ce_datacontenttype"]`` (if not JSON) |
    | ``dataschema`` | ``extensions["ce_dataschema"]`` |

    **Protean extensions**:

    | CE Extension | Protean Destination |
    |---|---|
    | ``traceparent`` | ``headers.traceparent`` |
    | ``proteancorrelationid`` | ``domain.correlation_id`` |
    | ``proteancausationid`` | ``domain.causation_id`` |
    | ``proteanchecksum`` | ``envelope.checksum``. Without it, Protean computes the checksum from ``data`` |
    | ``proteankind`` | ``domain.kind``, which is ``"EVENT"`` without it |
    | ``sequence`` | ``domain.sequence_id`` |

    All other CloudEvents extension attributes are preserved in
    ``metadata.extensions``.

    Args:
        cloudevent: A dict conforming to the CloudEvents v1.0 JSON
            format (structured content mode).

    Returns:
        A ``Message`` ready for dispatch, persistence, or conversion
        to a domain object via ``to_domain_object()``.

    Raises:
        ValueError: If required CloudEvents attributes are missing
            or ``specversion`` is not ``"1.0"``.
        ValidationError: An extension attribute holds a value JSON
            cannot hold, such as a ``datetime``, ``bytes`` or ``NaN``.

    Example, consuming an external CloudEvent in a subscriber::

        class OrderEventsSubscriber(Subscriber, stream="orders"):
            def __call__(self, payload: dict) -> None:
                message = Message.from_cloudevent(payload)
                # Access data
                order_id = message.data["order_id"]

    Example, round-tripping a Protean CloudEvent::

        original = Message.from_domain_object(event)
        ce = original.to_cloudevent()
        restored = Message.from_cloudevent(ce)
        domain_event = restored.to_domain_object()

    The [CloudEvents v1.0.2 specification](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md)
    defines each attribute.
    """
    cls._check_cloudevent_required(cloudevent)

    ce_data: dict[str, Any] = cloudevent.get("data", {})

    traceparent_raw = cloudevent.get("traceparent")
    checksum = cloudevent.get("proteanchecksum")

    ce_time = cls._parse_cloudevent_time(cloudevent.get("time"))

    traceparent: TraceParent | None = None
    if traceparent_raw and isinstance(traceparent_raw, str):
        traceparent = TraceParent.build(traceparent_raw)

    headers = MessageHeaders(
        id=cloudevent["id"],
        type=cloudevent["type"],
        time=ce_time,
        traceparent=traceparent,
    )

    envelope = MessageEnvelope(
        specversion=cloudevent["specversion"],
        checksum=checksum or MessageEnvelope.compute_checksum(ce_data),
    )

    domain_meta = DomainMeta(
        kind=cloudevent.get("proteankind", MessageType.EVENT.value),
        correlation_id=cloudevent.get("proteancorrelationid"),
        causation_id=cloudevent.get("proteancausationid"),
        sequence_id=cloudevent.get("sequence"),
    )

    metadata = Metadata(
        headers=headers,
        envelope=envelope,
        domain=domain_meta,
        extensions=cls._extensions_from_cloudevent(cloudevent),
    )

    return cls(data=ce_data, metadata=metadata)
```

______________________________________________________________________

## MessageEnvelope

```
MessageEnvelope(*args: Any, **kwargs: Any)
```

Bases: `ValueObject`

The integrity checksum and format version of a message.

Source code in `src/protean/core/value_object.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if not is_rebuilding_instance(self):
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)
    try:
        # ``replace()`` rebuilds this instance only. A value object that a
        # default factory or a validator builds here is new input.
        with rebuilding(active=is_rebuilding()):
            super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```

### build

```
build(payload: dict[str, Any]) -> MessageEnvelope
```

Return an envelope with the checksum of *payload*.

Source code in `src/protean/utils/eventing.py`

```
@classmethod
def build(cls, payload: dict[str, Any]) -> "MessageEnvelope":
    """Return an envelope with the checksum of *payload*."""
    return cls(checksum=cls.compute_checksum(payload))
```

### compute_checksum

```
compute_checksum(payload: dict[str, Any]) -> str
```

Return the SHA-256 checksum of *payload* as sorted, compact JSON.

Source code in `src/protean/utils/eventing.py`

```
@classmethod
def compute_checksum(cls, payload: dict[str, Any]) -> str:
    """Return the SHA-256 checksum of *payload* as sorted, compact JSON."""
    json_data = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(json_data.encode("utf-8")).hexdigest()
```

______________________________________________________________________

## Metadata

```
Metadata(*args: Any, **kwargs: Any)
```

Bases: `ValueObject`

All the metadata of a command or event.

`event_store` is set after persistence. Message enrichers fill `extensions`. An application registers them with `domain.register_event_enricher()` or `domain.register_command_enricher()`. Protean persists `extensions` with the rest of the metadata. The map survives a serialization round trip.

Source code in `src/protean/core/value_object.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if not is_rebuilding_instance(self):
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)
    try:
        # ``replace()`` rebuilds this instance only. A value object that a
        # default factory or a validator builds here is new input.
        with rebuilding(active=is_rebuilding()):
            super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```

An event or a command rebuilt from a stored message keeps its stored `origin_stream`, `correlation_id` and `causation_id`, also when a stored value is empty.

`_metadata.event_store` holds the `position` and the `global_position` of a message read from the event store. It is `None` on a new message.

This metadata belongs to an event of an event-sourced `User` aggregate:

```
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

______________________________________________________________________

## MessageHeaders

```
MessageHeaders(*args: Any, **kwargs: Any)
```

Bases: `ValueObject`

The transport headers of a message.

A process manager stores its state in transition events. Some attributes differ on a transition event.

| ATTRIBUTE         | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                  |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `id`              | The unique identifier of the message. The ID of an event is its stream and its sequence_id joined by a hyphen, such as auth::user-1234-0.1. The ID of a command is a UUID4. **TYPE:** \`str                                                                                                                                                                                  |
| `time`            | The time the message was created, in UTC. to_dict() writes it in ISO 8601 format. It is None on a transition event. **TYPE:** \`datetime                                                                                                                                                                                                                                     |
| `type`            | The type of the message. A class of the domain has the type <DomainName>.<ClassName>.v<version>, such as Shipping.OrderShipped.v1. A class mapped with domain.register_external_event() has the string given in that call. **TYPE:** \`str                                                                                                                                   |
| `stream`          | The stream that holds the message. An event of the User aggregate with identity 1234 in the Auth domain goes to auth::user-1234, its fact event to auth::user-fact-1234, and a command to auth::user:command-1234. A command with no identifier field gets a new UUID4 in place of the identity. The domain name is normalized, such as my_shop for My Shop. **TYPE:** \`str |
| `traceparent`     | The W3C Trace Context of the request that led to the message. Protean takes it from the current OpenTelemetry span. It is None when no trace is active, and on a transition event. A tracing backend uses it to connect the processing that started from one request. **TYPE:** \`TraceParent                                                                                |
| `idempotency_key` | The key a caller gives a command for deduplication. **TYPE:** \`str                                                                                                                                                                                                                                                                                                          |
| `deadline`        | The absolute UTC time after which a command must not run. A command issued while another command is handled inherits its deadline, unless the caller sets one. An event carries no deadline, so a command that an event handler issues inherits none. **TYPE:** \`datetime                                                                                                   |

Source code in `src/protean/core/value_object.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if not is_rebuilding_instance(self):
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)
    try:
        # ``replace()`` rebuilds this instance only. A value object that a
        # default factory or a validator builds here is new input.
        with rebuilding(active=is_rebuilding()):
            super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```

### build

```
build(**kwargs: Any) -> MessageHeaders
```

Return headers built from *kwargs*, parsing a `traceparent` string.

Source code in `src/protean/utils/eventing.py`

```
@classmethod
def build(cls, **kwargs: Any) -> "MessageHeaders":
    """Return headers built from *kwargs*, parsing a ``traceparent`` string."""
    headers = kwargs.copy()
    if "traceparent" in headers and isinstance(headers["traceparent"], str):
        headers["traceparent"] = TraceParent.build(headers["traceparent"])
    return cls(**headers)
```

### is_expired

```
is_expired(now: datetime | None = None) -> bool
```

Return `True` when a deadline is set and has already passed.

| PARAMETER | DESCRIPTION                                                                                                                                                                                                                                                                     |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `now`     | Reference time to compare against. Defaults to the active domain's clock (current_domain.clock) when a domain context is active, or the real current UTC time otherwise, so the method stays usable in a plain script. Naive deadlines are treated as UTC. **TYPE:** \`datetime |

Source code in `src/protean/utils/eventing.py`

```
def is_expired(self, now: datetime | None = None) -> bool:
    """Return ``True`` when a deadline is set and has already passed.

    Args:
        now: Reference time to compare against. Defaults to the active
            domain's clock (``current_domain.clock``) when a domain context
            is active, or the real current UTC time otherwise, so the method
            stays usable in a plain script. Naive deadlines are treated as
            UTC.
    """
    if self.deadline is None:
        return False

    reference = ensure_utc(now) if now else _domain_now()
    return reference > ensure_utc(self.deadline)
```

[Correlation and causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) shows how Protean fills `correlation_id` and `causation_id`, two attributes of `DomainMeta`:

## DomainMeta

```
DomainMeta(*args: Any, **kwargs: Any)
```

Bases: `ValueObject`

The domain context of a message: its class, stream and causal chain.

A process manager stores its state in transition events. Some attributes differ on a transition event.

| ATTRIBUTE          | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `fqn`              | The fully qualified name of the message class. Protean finds the class of a stored message by the type header instead. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                   |
| `kind`             | "EVENT" or "COMMAND". While a subscriber handles a message from a broker, the message in context has "BROKER_MESSAGE". A record of a subscription's read position, failed messages or recovery checkpoint has "READ_POSITION". **TYPE:** \`str                                                                                                                                                                                                                                                                                           |
| `origin_stream`    | The stream of the event whose handler issued the command. An event raised while that command is handled carries the same value. On a "READ_POSITION" record, it is the stream category of the subscription. Otherwise it is None. Use it to find the aggregate whose event led to this message. **TYPE:** \`str                                                                                                                                                                                                                          |
| `stream_category`  | The stream category of the message, with the domain name, such as auth::user. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `version`          | The version of the message class. A class sets its own version with the __version__ attribute or the version class keyword. **TYPE:** `int`                                                                                                                                                                                                                                                                                                                                                                                              |
| `sequence_id`      | The place of the event in its aggregate. On an event-sourced aggregate, it is the position of the event in its stream, such as "3". A fact event of that aggregate carries the aggregate version, which can differ from the position in the fact event stream. On any other aggregate, it is the aggregate version that the next save stores and the number of the event within that save, such as "3.2" for the second event. On a transition event, it is the version of the process manager. It is None on a command. **TYPE:** \`str |
| `asynchronous`     | Whether the Protean server handles the message later. An event that an aggregate raises takes it from the domain's event_processing config. When it is False on that event, the handlers run in the process that saved the aggregate. A transition event has True under either setting. **TYPE:** `bool`                                                                                                                                                                                                                                 |
| `expected_version` | The stream version expected when the message is written. **TYPE:** \`int                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `priority`         | The processing priority of a command. The engine rebuilds the processing_priority() context from it when it handles the command asynchronously. **TYPE:** `int`                                                                                                                                                                                                                                                                                                                                                                          |
| `correlation_id`   | The ID of the causal chain. A new event copies the ID of the message being handled, and has None when no message is handled. domain.process() gives a command the first ID it finds: its correlation_id argument, the ID of the message being handled, or the ID that DomainContextMiddleware set for the HTTP request. When it finds none, it generates a UUID4 hex. **TYPE:** \`str                                                                                                                                                    |
| `causation_id`     | The message ID (headers.id) of the message that directly caused this one, such as testdomain::order-abc123-3. It is None for the first message in a chain. **TYPE:** \`str                                                                                                                                                                                                                                                                                                                                                               |

Source code in `src/protean/core/value_object.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if not is_rebuilding_instance(self):
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)
    try:
        # ``replace()`` rebuilds this instance only. A value object that a
        # default factory or a validator builds here is new input.
        with rebuilding(active=is_rebuilding()):
            super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```
