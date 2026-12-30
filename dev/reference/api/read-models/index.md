# Read Models

Projections are read-optimized views. Projectors maintain them by reacting to domain events. Together, projections and projectors form the read side of CQRS.

**Guides:** [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)

______________________________________________________________________

## Projection

```
Projection(*args: Any, **kwargs: Any)
```

Bases: `Element`, `BaseModel`, `OptionsMixin`

Base class for projections, read-optimized views that projectors update from events.

Projections are mutable. Two projections are equal when their identifiers are equal. They accept basic field types and `ValueObject` fields. `Reference`, `HasOne` and `HasMany` fields are not allowed. A projection has exactly one identifier. It declares at most one field marked `identifier=True`, and a projection that declares none gets an added `id` field. A field named `id` is always the identifier. Each attribute of a `ValueObject` field can be queried on its own. See the Projections guide for storage and querying.

**Meta Options**

| Option                 | Type             | Default                  | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------- | ---------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `abstract`             | `bool`           | `False`                  | The class is a base for other projections. It cannot be instantiated. Set as a class keyword, or with `@domain.projection(abstract=True)` on a plain class, it gets no added `id`.                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `cache`                | `str`            | `None`                   | The cache that stores the projection, by its name in the cache config. When set, it replaces `database`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `externally_populated` | `bool`           | `False`                  | A subscriber or event handler fills the projection, instead of a `@projector` in this domain. Turns off the `PROJECTION_WITHOUT_PROJECTOR` check.                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `indexes`              | `tuple`          | `()`                     | `Index` declarations for the persistence layer. A raw SQL index from `Index.from_sql` raises `IncorrectUsageError`, because it belongs in a database model's `indexes`.                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `order_by`             | `tuple`          | `()`                     | The default sort of the projection's queries: field names, or paths into a value object field such as `ship__city`, each with an optional leading `-` for descending order. A query with no `order_by()` call sorts by it, and an `order_by()` call with at least one field replaces it. `Domain.init()` raises `IncorrectUsageError` for a value that is not a tuple or list, for any other name, and for a value object, list or dict field. On Elasticsearch, a `Decimal` field that the database model maps to no numeric type raises `IncorrectUsageError` on a read that uses this sort and on the save of a new record. |
| `database`             | `str`            | `"default"`              | The `[databases.*]` entry that persists the projection.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `schema_name`          | `str`            | Class name in snake case | The table or collection name Protean derives and stores on `meta_`. A database model's `schema_name` sets the table name, and passing `schema_name` here raises `ConfigurationError`.                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `limit`                | `int`            | `100`                    | The most results a query returns when it sets no limit of its own.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `suppress_checks`      | `tuple` of `str` | `()`                     | Diagnostic codes that `protean check` does not report for this projection.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values for the projection. **TYPE:** `Any` **DEFAULT:** `{}`                      |

| RAISES            | DESCRIPTION                                                       |
| ----------------- | ----------------------------------------------------------------- |
| `TypeError`       | A positional argument is passed.                                  |
| `ValidationError` | A field value fails validation, or a required field has no value. |

Example::

```
@domain.projection
class OrderSummary(BaseProjection):
    order_id: OrderId = field(identifier=True, max_length=36)
    customer_name: str = field(max_length=100)
    total_amount: float
    status: str = field(max_length=20)
    shipping_address: Address
```

Source code in `src/protean/core/projection.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    # Check ``abstract`` before Pydantic validates. An abstract class can
    # lack fields, and Pydantic would then raise a misleading error.
    if self.meta_.abstract is True:
        raise NotSupportedError(
            f"{self.__class__.__name__} class has been marked abstract"
            f" and cannot be instantiated"
        )

    if not is_rebuilding():
        refuse_init_false(type(self), kwargs)
        fill_time_roles(type(self), kwargs)

    # A flattened value object key such as ``address_street`` and the
    # ``ValueObject`` values must not reach Pydantic's ``__init__``,
    # because ``extra="forbid"`` rejects them.
    projection_cls = type(self)
    flattened = _pop_flattened_value_object_keys(projection_cls, kwargs)
    values = _split_init_values(
        kwargs,
        set(),
        lambda name: self._is_vo_descriptor(projection_cls, name),
    )

    stack: list[dict[str, Any]] = getattr(_projection_init_context, "stack", [])
    depth_before_init = len(stack)
    stack.append(
        {
            "descriptor_kwargs": values.descriptor_kwargs,
            "shadow_kwargs": values.shadow_kwargs,
            "failures": flattened,
        }
    )
    _projection_init_context.stack = stack

    # Raise the Pydantic errors and the missing required value objects
    # together.
    collected_errors: dict[str, list[str]] = {}
    collected_codes: list[str] = []

    try:
        super().__init__(**values.kwargs)
    except PydanticValidationError as e:
        collected_errors, collected_codes = pydantic_errors_and_codes(e, type(self))
        _collect_identity_overflow(
            projection_cls, values.kwargs, collected_errors, collected_codes
        )
        for name, err in flattened:
            _merge_validation_error(collected_errors, collected_codes, name, err)
    finally:
        # ``model_post_init`` pops this call's entry on a successful init.
        # When Pydantic validation raises before it runs, the entry is left
        # behind. Truncate to the pre-push depth so this call's entry is
        # balanced, without popping a parent's entry or double-popping one
        # ``model_post_init`` already removed.
        del stack[depth_before_init:]

    _add_missing_required_errors(
        projection_cls,
        values.descriptor_kwargs,
        values.shadow_kwargs,
        collected_errors,
    )

    if collected_errors:
        raise ValidationError(collected_errors, codes=collected_codes)
```

### state\_

```
state_: _EntityState
```

Return the projection's lifecycle state.

### \_\_validate_for_basic_field_types

```
__validate_for_basic_field_types() -> None
```

Raise `IncorrectUsageError` for a `Reference`, `HasOne` or `HasMany` field.

A `ValueObject` field is allowed, because its shadow fields store it flat.

Source code in `src/protean/core/projection.py`

```
@classmethod
def __validate_for_basic_field_types(cls) -> None:
    """Raise ``IncorrectUsageError`` for a ``Reference``, ``HasOne`` or ``HasMany`` field.

    A ``ValueObject`` field is allowed, because its shadow fields store it flat.
    """
    for field_name, field_obj in vars(cls).items():
        refuse_association_field(
            cls.__name__, DomainObjects.PROJECTION, field_name, field_obj
        )
```

### from_dict

```
from_dict(data: dict[str, Any], *, rebuild: bool = False) -> Self
```

Build an instance from `data` through the constructor.

Every field check and default fill runs as in the constructor. Each dict on a value object field, or in a list, set or dict of value objects, becomes an object of that value object class. A `from_dict` that the nested class overrides runs in create mode only. `data` and the dicts inside it stay unchanged.

Rebuild mode also takes `init=False` fields. It calls no `auto` generator and fills no time field, so it raises when the identifier, a time field or an `auto()` field is absent. It skips the length limit of a generated UUID identifier, and a required `ValueObject` field accepts `None`. Any other absent field takes its default or the value of its factory, and a required field with neither raises.

| PARAMETER | DESCRIPTION                                                                                        |
| --------- | -------------------------------------------------------------------------------------------------- |
| `data`    | The field values, keyed by field name. **TYPE:** `dict[str, Any]`                                  |
| `rebuild` | Whether data holds stored values, as to_dict() returns them. **TYPE:** `bool` **DEFAULT:** `False` |

| RETURNS | DESCRIPTION       |
| ------- | ----------------- |
| `Self`  | The new instance. |

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TypeError`       | data is not a dict.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `ValidationError` | A value fails a check. Create mode also refuses a key that starts with an underscore or names an init=False or @computed field. Rebuild mode refuses every underscore key and an absent value that it does not generate. One error holds the failures of the whole tree. After a refused underscore or init=False key, an absent value that rebuild mode does not generate or a failed nested build, the error also names each ValueObject value passed to the constructor whose check raises ValidationError. A class with its own __init__ does not get these ValueObject errors. When the constructor call on the incomplete values raises an exception other than ValidationError, such as a RuntimeError from a validator, the error leaves out the errors of that call and keeps the rest. When the check of a ValueObject value raises one, the error leaves out only that value. |

Source code in `src/protean/core/projection.py`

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
    time field or an ``auto()`` field is absent. It skips the length limit
    of a generated UUID identifier, and a required ``ValueObject`` field
    accepts ``None``. Any other absent field takes its default or the value
    of its factory, and a required field with neither raises.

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
            holds the failures of the whole tree. After a refused underscore
            or ``init=False`` key, an absent value that rebuild mode does not
            generate or a failed nested build, the error also names each
            ``ValueObject`` value passed to the constructor whose check
            raises ``ValidationError``. A class with its own ``__init__``
            does not get these ``ValueObject`` errors. When the constructor
            call on the incomplete values raises an exception other than
            ``ValidationError``, such as a ``RuntimeError`` from a validator,
            the error leaves out the errors of that call and keeps the rest.
            When the check of a ``ValueObject`` value raises one, the error
            leaves out only that value.
    """
    return build_from_dict(cls, data, rebuild=rebuild)
```

### __copy__

```
__copy__() -> Self
```

Return a shallow copy with its own state and its own lists, dicts and sets.

Source code in `src/protean/core/projection.py`

```
@override
def __copy__(self) -> Self:
    """Return a shallow copy with its own state and its own lists, dicts and sets."""
    copied = super().__copy__()
    copied._state = self._state.copy()
    # A shallow copy shares the field's lists, dicts and sets, which belong
    # to this projection, so a change through the copy would assign this one.
    bind_fields(copied)
    return copied
```

### to_dict

```
to_dict() -> dict[str, Any]
```

Return the field values as a dict, with `ValueObject` fields in their `as_dict()` form.

Source code in `src/protean/core/projection.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the field values as a dict, with ``ValueObject`` fields in their ``as_dict()`` form."""
    result: dict[str, Any] = {}
    for fname, shim in getattr(self, _FIELDS, {}).items():
        value = _field_value(self, fname)
        result[fname] = shim.as_dict(value)
    return result
```

______________________________________________________________________

## Projector

Bases: `Element`, `HandlerMixin`, `OptionsMixin`

Base class for projectors, which keep a projection up to date from domain events.

A projector names its projection with `projector_for` and can listen to events from several aggregates. The `@handle` decorator, or its alias `@on`, maps an event type to a handler method. A handler method receives the event as its only argument and creates, updates or deletes the projection record. See the Projectors guide for a walk-through.

**Meta Options**

| Option                 | Type                                 | Default           | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| ---------------------- | ------------------------------------ | ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`             | `bool`                               | `False`           | When `True`, the class is a base for other projectors. A class statement does not register it in a domain.                                                                                                                                                                                                                                                                                                                                                                                                            |
| `projector_for`        | `type` or `str`                      | Required          | The projection this projector maintains, as the class or its name.                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `aggregates`           | `list`                               | `[]`              | Aggregate classes whose events the projector handles. Protean derives `stream_categories` from them.                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `stream_categories`    | `list`                               | From `aggregates` | Stream categories to subscribe to. A value given here replaces the ones derived from `aggregates`. A value without `::` gets the domain prefix, and `$all` stays as written. The projector needs `aggregates` or `stream_categories`.                                                                                                                                                                                                                                                                                 |
| `retries`              | `int`                                | `None`            | Maximum retry attempts on a transient exception. Overrides the domain-level `server.transient_retry` config. `None` uses that config.                                                                                                                                                                                                                                                                                                                                                                                 |
| `backoff`              | `str`                                | `None`            | Delay strategy between retries: `"exponential"`, `"linear"` or `"fixed"`. `None` uses the `server.transient_retry` config.                                                                                                                                                                                                                                                                                                                                                                                            |
| `retry_exceptions`     | `type`, `str` or an iterable of them | `None`            | Exception classes or dotted paths treated as transient. They replace the configured set. `None` uses the `server.transient_retry` config.                                                                                                                                                                                                                                                                                                                                                                             |
| `sequential_by`        | `str`                                | `None`            | Name of a direct attribute on every handled event. Protean partitions each handled stream category by its value. Events with the same value in one category and priority lane are then processed one at a time, in order. Events from different categories can run at the same time. Partitioning applies only to a stream subscription on a broker that can partition streams. `None` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
| `subscription_type`    | `SubscriptionType` or `str`          | `None`            | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. `None` uses `server.default_subscription_type`.                                                                                                                                                                                                                                                                                                                                                                                        |
| `subscription_profile` | `SubscriptionProfile` or `str`       | `None`            | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from `[server.profiles]`.                                                                                                                                                                                                                                                                                                                                                                    |
| `subscription_config`  | `dict`                               | `{}`              | Custom configuration overrides that take precedence over profile defaults.                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `idempotent`           | `bool`                               | `False`           | Each handler method records a `(message_id, handler)` marker in the same unit of work as its writes. A redelivered event is then applied once on a transactional database. It has no effect on a cache-backed projection.                                                                                                                                                                                                                                                                                             |
| `suppress_checks`      | `tuple` of `str`                     | `()`              | Diagnostic codes that `protean check` does not report for this projector.                                                                                                                                                                                                                                                                                                                                                                                                                                             |

Example::

```
@domain.projector(projector_for=OrderSummary, aggregates=[Order])
class OrderSummaryProjector(BaseProjector):

    @on(OrderPlaced)
    def on_order_placed(self, event):
        repo = current_domain.repository_for(OrderSummary)
        repo.add(OrderSummary(
            order_id=event.order_id,
            status="placed",
        ))

    @on(OrderShipped)
    def on_order_shipped(self, event):
        repo = current_domain.repository_for(OrderSummary)
        summary = repo.get(event.order_id)
        summary.status = "shipped"
        repo.add(summary)
```
