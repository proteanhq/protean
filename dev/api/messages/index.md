# Messages

Commands, events and queries are the message types in Protean. Commands and events are immutable DTOs that carry data and tracing metadata. A query is a read intent that a query handler answers from a projection.

**Guides:** [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md) · [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md) · [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md) · [Queries](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)

______________________________________________________________________

## Command

```
Command(*args: Any, **kwargs: Any)
```

Bases: `BaseMessageType`

Base class for commands, immutable messages that ask an aggregate to change its state.

Name a command with an imperative verb (`PlaceOrder`, `RegisterUser`). A command handler processes it. Declare fields with type annotations and optional `Field` constraints. A command carries tracing metadata: correlation ID, causation ID and origin stream.

**Meta Options**

| Option            | Type             | Default | Description                                                                                                                                                                                                    |
| ----------------- | ---------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `part_of`         | `type` or `str`  | `None`  | The aggregate or process manager this command targets, as the class or its name. Required unless `abstract` is `True`.                                                                                         |
| `abstract`        | `bool`           | `False` | When `True`, the class is a base for other commands, and creating an instance raises `NotSupportedError`.                                                                                                      |
| `suppress_checks` | `tuple` of `str` | `()`    | Diagnostic codes that `protean check` does not report for this command.                                                                                                                                        |
| `version`         | `int`            | `None`  | The schema version, a positive integer that forms the `vN` suffix of the type string. `None` uses the `__version__` class attribute. `__version__` defaults to `1`. Setting both raises `IncorrectUsageError`. |
| `superseded_by`   | `type` or `str`  | `None`  | The command that replaces this one, as the class or its name. Registration checks the value's type. Nothing else reads it on a command.                                                                        |
| `lenient`         | `bool`           | `None`  | When `True`, reading a stored command drops fields the class no longer has. When `False`, such a field raises `DeserializationError`. `None` uses the domain's `lenient_deserialization` config.               |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values for the command. **TYPE:** `Any` **DEFAULT:** `{}`                         |

| RAISES            | DESCRIPTION                          |
| ----------------- | ------------------------------------ |
| `TypeError`       | A positional argument is passed.     |
| `ValidationError` | When a field value fails validation. |

Example::

```
PlaceOrder(order_id="abc", amount=100)
PlaceOrder(**(template | {"amount": 100}))
```

Source code in `src/protean/core/command.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    incoming_metadata = kwargs.pop("_metadata", None)
    rebuild = bool(kwargs.pop("_rebuild", False))
    if not rebuild and not is_rebuilding():
        refuse_init_false(type(self), kwargs)
        # A load keeps the stored payload, so a payload stored before the
        # field existed leaves the field unset.
        fill_time_roles(type(self), kwargs)
    # ``_version`` is an aggregate field outside the command schema, so the
    # command drops it.
    kwargs.pop("_version", None)

    # During a rebuild, a field validator that builds a value object from
    # stored values may pass its ``init=False`` fields.
    with rebuilding() if rebuild else contextlib.nullcontext():
        try:
            super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

    self._build_metadata(incoming_metadata, rebuild=rebuild)

    self._freeze_fields()
    object.__setattr__(self, "_initialized", True)
```

______________________________________________________________________

## Event

```
Event(*args: Any, **kwargs: Any)
```

Bases: `BaseMessageType`

Base class for domain events, the immutable facts of state changes in the domain.

Name events in the past tense (`OrderPlaced`, `CustomerRegistered`). An event carries metadata for tracing: correlation ID, causation ID and stream position.

Fields are declared with Python type annotations and optional `Field` constraints. See the events guide.

**Meta Options**

| Option            | Type             | Default | Description                                                                                                                                                                                                    |
| ----------------- | ---------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `part_of`         | `type` or `str`  | `None`  | The aggregate or process manager that raises this event, as the class or its name. Required unless `abstract` is `True`.                                                                                       |
| `abstract`        | `bool`           | `False` | When `True`, the class is a base for other events, and creating an instance raises `NotSupportedError`.                                                                                                        |
| `published`       | `bool`           | `False` | Whether the event is part of the bounded context's published language, whose shape other contexts may depend on.                                                                                               |
| `suppress_checks` | `tuple` of `str` | `()`    | Diagnostic codes that `protean check` does not report for this event.                                                                                                                                          |
| `version`         | `int`            | `None`  | The schema version, a positive integer that forms the `vN` suffix of the type string. `None` uses the `__version__` class attribute. `__version__` defaults to `1`. Setting both raises `IncorrectUsageError`. |
| `superseded_by`   | `type` or `str`  | `None`  | The event that replaces this one, as the class or its name. Raising a `deprecated` event emits a deprecation warning that names this replacement.                                                              |
| `lenient`         | `bool`           | `None`  | When `True`, reading a stored event drops fields the class no longer has. When `False`, such a field raises `DeserializationError`. `None` uses the domain's `lenient_deserialization` config.                 |

An aggregate method usually creates an event and passes it to `self.raise_()`.

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values for the event. **TYPE:** `Any` **DEFAULT:** `{}`                           |

| RAISES            | DESCRIPTION                      |
| ----------------- | -------------------------------- |
| `TypeError`       | A positional argument is passed. |
| `ValidationError` | A field value fails validation.  |

Example::

```
# Raised from an aggregate method
self.raise_(OrderPlaced(order_id=self.id, amount=self.total))

# A dict of values merged with a keyword value
OrderPlaced(**(template | {"amount": 100}))
```

Source code in `src/protean/core/event.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    incoming_metadata = kwargs.pop("_metadata", None)
    rebuild = bool(kwargs.pop("_rebuild", False))
    if not rebuild and not is_rebuilding():
        refuse_init_false(type(self), kwargs)
        # A load keeps the stored payload, so a payload stored before the
        # field existed leaves the field unset.
        fill_time_roles(type(self), kwargs)
    expected_version = kwargs.pop("_expected_version", -1)
    # ``_version`` belongs to the aggregate and is not in the event schema,
    # so the event drops it.
    kwargs.pop("_version", None)

    # During a rebuild, a field validator that builds a value object from
    # stored values may pass its ``init=False`` fields.
    with rebuilding() if rebuild else contextlib.nullcontext():
        try:
            super().__init__(**kwargs)
        except PydanticValidationError as e:
            raise validation_error_from_pydantic(e, type(self)) from e

    # ``_expected_version`` is a plain attribute outside the event's fields.
    # It is set before ``_initialized`` makes the event immutable.
    object.__setattr__(self, "_expected_version", expected_version)

    self._build_metadata(incoming_metadata, rebuild=rebuild)

    self._freeze_fields()
    object.__setattr__(self, "_initialized", True)
```

______________________________________________________________________

## Query

```
Query(*args: Any, **kwargs: Any)
```

Bases: `Element`, `ReadOnlyFields`, `OptionsMixin`, `Generic[TResult]`

Base class for queries, immutable objects that carry a request to read a projection.

Name a query with a descriptive verb, such as `GetOrdersByCustomer`. A query handler processes it. Setting a field after construction raises `IncorrectUsageError`. A query accepts only basic field types and `ValueObject` fields. A `Reference` or association field raises `IncorrectUsageError` when the class is defined.

A query may declare the type its handler returns by subscripting the base: `class GetOrderSummary(BaseQuery[OrderSummary])`. `domain.dispatch` then returns `OrderSummary` to a type checker. A bare `BaseQuery` subclass dispatches to `Any`.

**Meta Options**

| Option            | Type             | Default | Description                                                                                      |
| ----------------- | ---------------- | ------- | ------------------------------------------------------------------------------------------------ |
| `part_of`         | `type` or `str`  | `None`  | The projection this query reads, as the class or its name. Required unless `abstract` is `True`. |
| `abstract`        | `bool`           | `False` | When `True`, the class is a base for other queries and needs no `part_of`.                       |
| `suppress_checks` | `tuple` of `str` | `()`    | Diagnostic codes that `protean check` does not report for this query.                            |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values for the query. **TYPE:** `Any` **DEFAULT:** `{}`                           |

| RAISES            | DESCRIPTION                          |
| ----------------- | ------------------------------------ |
| `TypeError`       | A positional argument is passed.     |
| `ValidationError` | When a field value fails validation. |

Example::

```
GetOrdersByCustomer(customer_id="abc", status="pending")
GetOrdersByCustomer(**(template | {"page": 2}))
```

Source code in `src/protean/core/query.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    if not is_rebuilding():
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)

    try:
        super().__init__(**kwargs)
    except PydanticValidationError as e:
        raise validation_error_from_pydantic(e, type(self)) from e

    self._freeze_fields()
    object.__setattr__(self, "_initialized", True)
```

### payload

```
payload: dict[str, Any]
```

Field values of the query in serialized form, keyed by field name.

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

Source code in `src/protean/core/query.py`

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

### to_dict

```
to_dict() -> dict[str, Any]
```

Return a copy of `payload`.

Source code in `src/protean/core/query.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return a copy of ``payload``."""
    return self.payload.copy()
```
