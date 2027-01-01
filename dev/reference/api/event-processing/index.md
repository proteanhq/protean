# Event Processing

Subscribers consume external broker messages, process managers coordinate multi-step workflows, and upcasters convert stored event data from an older schema version to a newer one.

**Guides:** [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md) · [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md) · [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md)

______________________________________________________________________

## Subscriber

Bases: `Element`, `OptionsMixin`

Base class for subscribers, which consume messages from an external broker.

A subscriber is an anti-corruption layer at the domain boundary. It listens to a named broker stream and receives raw `dict` payloads instead of typed domain events. A subclass implements `__call__` to translate each payload into domain operations.

**Meta Options**

| Option            | Type             | Default     | Description                                                                                                                                                                                                                    |
| ----------------- | ---------------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `abstract`        | `bool`           | `False`     | When `True`, the class is a base for other subscribers. A class statement does not register it in a domain.                                                                                                                    |
| `broker`          | `str`            | `"default"` | The broker to consume from, by its name in the broker config.                                                                                                                                                                  |
| `stream`          | `str`            | Required    | The external stream or topic to subscribe to.                                                                                                                                                                                  |
| `suppress_checks` | `tuple` of `str` | `()`        | Diagnostic codes that `protean check` does not report for this subscriber.                                                                                                                                                     |
| `idempotent`      | `bool`           | `False`     | Records a delivery marker per message, so a redelivered message is applied once. The payload must carry `metadata.headers.id`, text of up to 255 characters, or `InsufficientDataError` is raised and `__call__` does not run. |
| `database`        | `str`            | `"default"` | The `[databases.*]` entry that stores the delivery markers. `domain.init()` raises `ConfigurationError` when it is not configured or has `managed = false`. Protean ignores it when `idempotent` is `False`.                   |

### __call__

```
__call__(payload: dict[str, Any]) -> None
```

Translate one payload from the broker stream into domain operations.

Source code in `src/protean/core/subscriber.py`

```
@abstractmethod
def __call__(self, payload: dict[str, Any]) -> None:
    """Translate one payload from the broker stream into domain operations."""
```

### handle_error

```
handle_error(exc: Exception, message: dict[str, Any]) -> None
```

Run custom error handling after a broker message fails to process.

The engine logs the failure, calls this method, and then moves on to the next message. The default does nothing. Override it to log more detail or to clean up. The engine logs an exception raised here and does not propagate it, so it does not stop the engine.

| PARAMETER | DESCRIPTION                                                                                                                                                                              |
| --------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `exc`     | The exception raised by __call__. For an idempotent subscriber, it can also be the InsufficientDataError raised before the call when the payload's id is unusable. **TYPE:** `Exception` |
| `message` | The payload being processed when the exception occurred. **TYPE:** `dict[str, Any]`                                                                                                      |

Source code in `src/protean/core/subscriber.py`

```
@classmethod
def handle_error(cls, exc: Exception, message: dict[str, Any]) -> None:
    """Run custom error handling after a broker message fails to process.

    The engine logs the failure, calls this method, and then moves on to
    the next message. The default does nothing. Override it to log more
    detail or to clean up. The engine logs an exception raised here and
    does not propagate it, so it does not stop the engine.

    Args:
        exc: The exception raised by ``__call__``. For an idempotent
            subscriber, it can also be the ``InsufficientDataError`` raised
            before the call when the payload's id is unusable.
        message: The payload being processed when the exception occurred.
    """
```

______________________________________________________________________

## ProcessManager

```
ProcessManager(*args: Any, **kwargs: Any)
```

Bases: `Element`, `BaseModel`, `HandlerMixin`, `OptionsMixin`

Base class for process managers, which coordinate a business process across aggregates.

A process manager handles events from several aggregate streams and keeps its own state between them. Each handler names a `correlate` field, and Protean sends the event to the process manager instance with that correlation value. A handler issues commands to move the process forward. After each handler method runs, the process manager saves its state as a transition event in the event store. See the Process Managers guide for a walk-through.

**Meta Options**

| Option                 | Type                           | Default                  | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ---------------------- | ------------------------------ | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`             | `bool`                         | `False`                  | The class is a base for other process managers and cannot be instantiated.                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `stream_category`      | `str`                          | Class name in snake case | The stream category that holds the process manager's transition events. Protean adds the domain prefix.                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `stream_categories`    | `list`                         | From `aggregates`        | Stream categories to subscribe to. A value without `::` gets the domain prefix. Without it or `aggregates`, Protean uses the categories of the aggregates whose events the handlers take.                                                                                                                                                                                                                                                                                                                                                   |
| `aggregates`           | `list`                         | `[]`                     | Aggregate classes whose events the process manager handles. Protean derives `stream_categories` from them.                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `sequential_by`        | `bool`                         | `None`                   | With `True`, Protean partitions each subscribed category by the field that each handler's `correlate` names. Two events for one process manager instance then never run at the same time. Events within one category and priority lane run in order. Events from different categories have no fixed order. Partitioning applies only to a stream subscription on a broker that can partition streams. `None` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
| `subscription_type`    | `SubscriptionType` or `str`    | `None`                   | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. `None` uses `server.default_subscription_type`.                                                                                                                                                                                                                                                                                                                                                                                                              |
| `subscription_profile` | `SubscriptionProfile` or `str` | `None`                   | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from `[server.profiles]`.                                                                                                                                                                                                                                                                                                                                                                                          |
| `subscription_config`  | `dict`                         | `{}`                     | Custom configuration overrides that take precedence over profile defaults.                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `suppress_checks`      | `tuple` of `str`               | `()`                     | Diagnostic codes that `protean check` does not report for this process manager.                                                                                                                                                                                                                                                                                                                                                                                                                                                             |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values for the process manager. **TYPE:** `Any` **DEFAULT:** `{}`                 |

| RAISES      | DESCRIPTION                      |
| ----------- | -------------------------------- |
| `TypeError` | A positional argument is passed. |

Example::

```
class OrderFulfillmentPM(
    ProcessManager,
    stream_categories=["ecommerce::order", "ecommerce::payment"],
):
    order_id: OrderId | None = None
    status: str = "new"

    @handle(OrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.status = "awaiting_payment"
        current_domain.process(RequestPayment(order_id=event.order_id))

    @handle(PaymentConfirmed, correlate="order_id")
    def on_payment_confirmed(self, event: PaymentConfirmed) -> None:
        self.status = "completed"
        self.mark_as_complete()
```

Source code in `src/protean/core/process_manager.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if self.meta_.abstract is True:
        raise NotSupportedError(
            f"{self.__class__.__name__} class has been marked abstract"
            f" and cannot be instantiated"
        )
    if not is_rebuilding():
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)

    try:
        super().__init__(**kwargs)
    except ValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e
```

### \_\_track_id_field

```
__track_id_field() -> None
```

Find the field marked `identifier=True` and record its name.

Source code in `src/protean/core/process_manager.py`

```
@classmethod
def __track_id_field(cls) -> None:
    """Find the field marked ``identifier=True`` and record its name."""
    id_fld = next(
        (
            field
            for _, field in getattr(cls, _FIELDS, {}).items()
            if getattr(field, "identifier", False)
        ),
        None,
    )
    if id_fld is not None:
        setattr(cls, _ID_FIELD_NAME, id_fld.field_name)
```

### from_dict

```
from_dict(data: dict[str, Any], *, rebuild: bool = False) -> Self
```

Build an instance from `data` through the constructor.

Every field check and default fill runs as in the constructor. Each dict on a value object field, or in a list, set or dict of value objects, becomes an object of that value object class. A `from_dict` that the nested class overrides runs in create mode only. `data` and the dicts inside it stay unchanged.

Rebuild mode also takes `init=False` fields. It calls no `auto` generator and fills no time field, so it raises when the identifier, a time field or an `auto()` field is absent. Any other absent field takes its default or the value of its factory, and a required field with neither raises.

| PARAMETER | DESCRIPTION                                                                                        |
| --------- | -------------------------------------------------------------------------------------------------- |
| `data`    | The field values, keyed by field name. **TYPE:** `dict[str, Any]`                                  |
| `rebuild` | Whether data holds stored values, as to_dict() returns them. **TYPE:** `bool` **DEFAULT:** `False` |

| RETURNS | DESCRIPTION       |
| ------- | ----------------- |
| `Self`  | The new instance. |

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TypeError`       | data is not a dict.                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `ValidationError` | A value fails a check. Create mode also refuses a key that starts with an underscore or names an init=False or @computed field. Rebuild mode refuses every underscore key and an absent value that it does not generate. One error holds the failures of the whole tree. It leaves out the field checks of the outer class when code of that class, such as a validator, raises anything other than ValidationError on the incomplete values. |

Source code in `src/protean/core/process_manager.py`

```
@classmethod
def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
    """Build an instance from ``data`` through the constructor.

    Every field check and default fill runs as in the constructor. Each
    dict on a value object field, or in a list, set or dict of value
    objects, becomes an object of that value object class. A ``from_dict``
    that the nested class overrides runs in create mode only. ``data`` and
    the dicts inside it stay unchanged.

    Rebuild mode also takes ``init=False`` fields. It calls no ``auto``
    generator and fills no time field, so it raises when the identifier, a
    time field or an ``auto()`` field is absent. Any other absent field takes
    its default or the value of its factory, and a required field with
    neither raises.

    Args:
        data: The field values, keyed by field name.
        rebuild: Whether ``data`` holds stored values, as ``to_dict()``
            returns them.

    Returns:
        The new instance.

    Raises:
        TypeError: ``data`` is not a dict.
        ValidationError: A value fails a check. Create mode also refuses a
            key that starts with an underscore or names an ``init=False``
            or ``@computed`` field. Rebuild mode refuses every underscore key
            and an absent value that it does not generate. One error
            holds the failures of the whole tree. It leaves out the field
            checks of the outer class when code of that class, such as a
            validator, raises anything other than ``ValidationError`` on the
            incomplete values.
    """
    return build_from_dict(cls, data, rebuild=rebuild)
```

### mark_as_complete

```
mark_as_complete() -> None
```

End the process for this instance, so it handles no further events.

Source code in `src/protean/core/process_manager.py`

```
def mark_as_complete(self) -> None:
    """End the process for this instance, so it handles no further events."""
    self._is_complete = True
```

### to_dict

```
to_dict() -> dict[str, Any]
```

Return the public field values as a dict.

Source code in `src/protean/core/process_manager.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the public field values as a dict."""
    result: dict[str, Any] = {}
    for fname, shim in getattr(self, _FIELDS, {}).items():
        if fname.startswith("_"):
            continue
        result[fname] = shim.as_dict(_field_value(self, fname))
    return result
```

### __eq__

```
__eq__(other: object) -> bool
```

Return True for the same class and the same correlation value.

An instance with no correlation value equals only itself.

Source code in `src/protean/core/process_manager.py`

```
@override
def __eq__(self, other: object) -> bool:
    """Return True for the same class and the same correlation value.

    An instance with no correlation value equals only itself.
    """
    if type(other) is not type(self):
        return False
    if self._correlation_value is None:
        return self is other
    return self._correlation_value == cast(Self, other)._correlation_value
```

______________________________________________________________________

## Upcaster

Bases: `Element`, `OptionsMixin`

Base class for upcasters, which convert stored event payloads to a newer schema.

A subclass implements `upcast()`. It takes the raw event payload as the event store holds it. It returns a payload that fits the schema of `to_version`. Protean can then deserialize events stored before the event class changed.

**Meta Options**

| Option         | Type            | Default  | Description                                                                                                                                                                                                 |
| -------------- | --------------- | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`     | `bool`          | `False`  | When `True`, the class is a base for other upcasters. A class statement does not register it in a domain.                                                                                                   |
| `event_type`   | `type` or `str` | Required | The current event class this upcaster converts payloads for, as the class or its name. Protean resolves a name when it builds the upcaster chain. A name that matches no event raises `ConfigurationError`. |
| `from_version` | `int`           | Required | The version of the payload `upcast()` reads, a positive integer.                                                                                                                                            |
| `to_version`   | `int`           | Required | The version of the payload `upcast()` returns, a positive integer other than `from_version`.                                                                                                                |

Example::

```
class UpcastOrderPlacedV1ToV2(
    Upcaster, event_type=OrderPlaced, from_version=1, to_version=2
):
    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data
```

### upcast

```
upcast(data: dict[str, Any]) -> dict[str, Any]
```

Return the event payload `data` converted to the schema of `to_version`.

Protean calls it each time it reads an event stored at `from_version`. The method can change `data` in place or return a new dict. When `data` is the stored payload, a change in place also changes the `data` of the `Message` being read. Return a new dict when your code converts one `Message` more than once.

| PARAMETER | DESCRIPTION                                                                                                                                                                                                                         |
| --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `data`    | The raw event payload at from_version. It is the stored payload, or the dict that the previous upcaster of the chain returned. Each stored value is in its serialized form, such as text for a datetime. **TYPE:** `dict[str, Any]` |

Source code in `src/protean/core/upcaster.py`

```
@abstractmethod
def upcast(self, data: dict[str, Any]) -> dict[str, Any]:
    """Return the event payload ``data`` converted to the schema of ``to_version``.

    Protean calls it each time it reads an event stored at ``from_version``.
    The method can change ``data`` in place or return a new dict. When
    ``data`` is the stored payload, a change in place also changes the
    ``data`` of the ``Message`` being read. Return a new dict when your code
    converts one ``Message`` more than once.

    Args:
        data: The raw event payload at ``from_version``. It is the stored
            payload, or the dict that the previous upcaster of the chain
            returned. Each stored value is in its serialized form, such as
            text for a ``datetime``.
    """
    ...
```
