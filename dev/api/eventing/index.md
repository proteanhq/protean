# Eventing internals

Message envelope and metadata classes for the event transport layer. These classes define how domain events and commands are serialized, routed, and traced through the system.

## MessageEnvelope

```
MessageEnvelope(*args: Any, **kwargs: Any)
```

Bases: `BaseValueObject`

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
        # ``replace()`` rebuilds this instance only. A value object built
        # here from one of its values is new input, also one of this class.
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

Bases: `BaseValueObject`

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
        # ``replace()`` rebuilds this instance only. A value object built
        # here from one of its values is new input, also one of this class.
        with rebuilding(active=is_rebuilding()):
            super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```
