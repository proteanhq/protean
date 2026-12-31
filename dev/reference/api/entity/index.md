# Entity

Base class for entities, domain objects with unique identity that live within an aggregate. Entities are always accessed through their parent aggregate and cannot exist independently.

See [Entities guide](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md) for practical usage and [Entities concept](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) for design rationale.

Bases: `Element`, `BaseModel`, `OptionsMixin`

Base class for entities, domain objects with a unique identity inside an aggregate.

Entities are mutable. Two entities are equal when they have the same identifier, whatever their other attribute values. Assigning a field validates the new value. Once an aggregate holds the entity, the assignment also runs the entity's pre and post invariants.

Fields are declared with Python type annotations and optional `Field` constraints. An `id` identity field is added unless one is declared with `identifier=True`.

The `state_` property reports whether the entity is new, persisted, changed or destroyed. Events an entity raises are recorded on its aggregate root. See the entities guide.

**Meta Options**

| Option              | Type               | Default                  | Description                                                                                                                                                                           |
| ------------------- | ------------------ | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`          | `bool`             | `False`                  | When `True`, the class is a base for other entities. It needs no `part_of`, and creating an instance raises `NotSupportedError`. A class statement adds no `id` field to it.          |
| `part_of`           | `type` or `str`    | Required                 | The aggregate this entity belongs to, or the parent entity for a nested entity, as the class or its name.                                                                             |
| `auto_add_id_field` | `bool`             | `True`                   | Whether Protean adds an `id` identity field when no field sets `identifier=True`.                                                                                                     |
| `indexes`           | `tuple` of `Index` | `()`                     | Indexes the persistence layer creates for the entity's table. A raw SQL index from `Index.from_sql` raises `IncorrectUsageError`, because it belongs in a database model's `indexes`. |
| `schema_name`       | `str`              | Class name in snake case | The table or collection name Protean derives and stores on `meta_`. A database model's `schema_name` sets the table name, and passing `schema_name` here raises `ConfigurationError`. |
| `limit`             | `int`              | `100`                    | The number of records a query returns when it sets no limit. `None` or a negative value removes the limit.                                                                            |
| `suppress_checks`   | `tuple` of `str`   | `()`                     | Diagnostic codes that `protean check` does not report for this entity.                                                                                                                |

An entity takes no `database` option. `domain.init()` sets `meta_.database` on a concrete entity to its aggregate's `database`.

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values. **TYPE:** `Any` **DEFAULT:** `{}`                                         |

| RAISES      | DESCRIPTION                      |
| ----------- | -------------------------------- |
| `TypeError` | A positional argument is passed. |

Source code in `src/protean/core/entity.py`

```
def __init__(self, *args: Any, **kwargs: Any) -> None:
    if args:
        _refuse_positional(type(self))
    _refuse_unresolved_part_of(type(self))
    event_sourced = _in_event_sourced_cluster(type(self))
    if not is_rebuilding():
        # A time role with ``init=False`` gets the ``@apply`` message, so
        # this check runs first.
        if event_sourced:
            refuse_time_role_values(type(self), kwargs)
        refuse_init_false(type(self), kwargs)
    if not event_sourced:
        fill_time_roles(type(self), kwargs)
    owner = kwargs.pop("_owner", None)
    root = kwargs.pop("_root", None)
    # ``_version`` is a private attribute. ``kwargs`` accepts it for
    # backward compatibility, as in repository hydration, and
    # ``model_post_init`` sets it after init.
    _version_value = kwargs.pop("_version", None)

    entity_cls = type(self)
    # Pydantic would report a flattened value object key such as
    # ``billing_address_street`` as an extra input. The key is taken out
    # here and reported with a message that names the value object field.
    flattened = _pop_flattened_value_object_keys(entity_cls, kwargs)

    # Pydantic's ``__init__`` rejects ``Reference`` link fields
    # (``order_id``) under ``extra="forbid"``. ``_write_shadow_values`` sets them.
    # ``_split_init_values`` takes them out of ``kwargs`` before Pydantic
    # init, with the association and value object descriptor values.
    values = _split_init_values(
        kwargs,
        _shadow_field_names(entity_cls),
        lambda name: self._get_class_descriptor(entity_cls, name) is not None,
    )
    descriptor_kwargs = values.descriptor_kwargs
    shadow_kwargs = values.shadow_kwargs
    values.kwargs.update(_declared_link_values(entity_cls, descriptor_kwargs))

    collected_errors: dict[str, list[str]] = {}
    collected_codes: list[str] = []

    # ``model_post_init`` runs inside ``super().__init__()`` and reads the
    # descriptor and shadow kwargs from this stack.
    stack: list[dict[str, Any]] = getattr(_init_context, "stack", [])
    depth_before_init = len(stack)
    stack.append(
        {
            "descriptor_kwargs": descriptor_kwargs,
            "shadow_kwargs": shadow_kwargs,
            "failures": flattened,
            "owner": owner,
            "root": root,
            "_version": _version_value,
            "children": _supplied_children.get(),
        }
    )
    _init_context.stack = stack

    try:
        super().__init__(**values.kwargs)
    except PydanticValidationError as e:
        collected_errors, collected_codes = pydantic_errors_and_codes(e, type(self))
        # ``model_post_init`` did not run, so the descriptor fields were
        # never validated. Validate them here so every failing field
        # reports at once.
        _collect_descriptor_errors(
            entity_cls, descriptor_kwargs, collected_errors, collected_codes
        )
        if not _applying_to(self, root):
            _collect_identity_overflow(
                entity_cls, values.kwargs, collected_errors, collected_codes
            )
        for name, err in flattened:
            _merge_validation_error(collected_errors, collected_codes, name, err)
    finally:
        # ``model_post_init`` pops this call's entry when init succeeds.
        # Init can raise before ``model_post_init`` runs: Pydantic field
        # validation fails, or an abstract class is rejected. The entry then
        # stays on the stack. The snapshot loader catches such errors in a
        # loop when it reloads a stale aggregate, and it would leak one
        # entry per attempt. Truncating to the depth before the push
        # removes this call's entry on any construction error, and leaves a
        # parent's entry in place. A pop would remove a parent's entry when
        # ``model_post_init`` has already popped this one.
        del stack[depth_before_init:]

    _add_missing_required_errors(
        entity_cls, descriptor_kwargs, shadow_kwargs, collected_errors
    )

    if collected_errors:
        raise ValidationError(collected_errors, codes=collected_codes)
```

## state\_

```
state_: _EntityState
```

Lifecycle state of the entity: new, persisted, changed or destroyed.

Protean sets the state. The entities of a state-stored aggregate, and the aggregate itself, have four boolean properties to read it through:

| Property       | `True` when                                                                                                                 |
| -------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `is_new`       | No save has stored the entity yet. The next save of its aggregate inserts a row.                                            |
| `is_persisted` | The entity was loaded or saved. It stays `True` while the entity has unsaved changes.                                       |
| `is_changed`   | A loaded or saved entity has unsaved changes. The next save of its aggregate updates its row.                               |
| `is_destroyed` | A save or a delete has removed the entity's row. An entity taken out of its parent keeps its earlier state until that save. |

An event-sourced aggregate and its entities have no rows. After a load, `is_new` is `True` and `is_persisted` is `False` for each of them.

## from_dict

```
from_dict(data: dict[str, Any], *, rebuild: bool = False) -> Self
```

Build an instance from `data` through the constructor.

Every field check and default fill runs as in the constructor. The `post` invariants of an aggregate or a value object run too. An entity's invariants wait until an aggregate holds the entity. Each dict on a value object, `HasOne` or `HasMany` field, or in a list, set or dict of value objects, becomes an object of the class the field names. A `from_dict` that the nested class overrides runs in create mode only. `data` and the dicts inside it stay unchanged.

Rebuild mode also takes `init=False` fields and the `_version` of an aggregate. It calls no `auto` generator and fills no time field, so it raises when the identifier, a time field or an `auto()` field is absent. It skips the length limit of a generated UUID identifier, and a required `ValueObject` field accepts `None`. An absent time field of an event-sourced aggregate or its entity stays unset, because an event sets it. Any other absent field takes its default or the value of its factory, and a required field with neither raises.

| PARAMETER | DESCRIPTION                                                                                        |
| --------- | -------------------------------------------------------------------------------------------------- |
| `data`    | The field values, keyed by field name. **TYPE:** `dict[str, Any]`                                  |
| `rebuild` | Whether data holds stored values, as to_dict() returns them. **TYPE:** `bool` **DEFAULT:** `False` |

| RETURNS | DESCRIPTION       |
| ------- | ----------------- |
| `Self`  | The new instance. |

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TypeError`       | data is not a dict.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `ValidationError` | A value fails a check. Create mode also refuses a key that starts with an underscore or names an init=False or @computed field. Rebuild mode refuses every underscore key but the \_version of an aggregate and the link name of a Reference, and an absent value that it does not generate. One error holds every failed key, field check and nested value object invariant of the whole tree. After a refused underscore or init=False key, a stored \_version of the wrong type, an absent value that rebuild mode does not generate or a failed nested build, the error also names each HasOne or HasMany value of the wrong type among the values passed to the constructor. A class with its own __init__ does not get these type errors. When the constructor call on the incomplete values raises an exception other than ValidationError, such as a RuntimeError from a validator, the error leaves out the field checks of the outer class and keeps the rest. The invariants of an aggregate and its entities run only when all of those pass. The min_length, max_length and validators rules of the aggregate's child entity fields run with them, and the error holds both failures. Create mode reports an omitted required child entity field with failed field checks too. |

Source code in `src/protean/core/entity.py`

```
@classmethod
def from_dict(cls, data: dict[str, Any], *, rebuild: bool = False) -> Self:
    """Build an instance from ``data`` through the constructor.

    Every field check and default fill runs as in the constructor. The
    ``post`` invariants of an aggregate or a value object run too. An
    entity's invariants wait until an aggregate holds the entity. Each dict
    on a value object, ``HasOne`` or ``HasMany`` field, or in a list, set or
    dict of value objects, becomes an object of the class the field names. A
    ``from_dict`` that the nested class overrides runs in create mode only.
    ``data`` and the dicts inside it stay unchanged.

    Rebuild mode also takes ``init=False`` fields and the ``_version`` of an
    aggregate. It calls no ``auto`` generator and fills no time field, so it
    raises when the identifier, a time field or an ``auto()`` field is
    absent. It skips the length limit of a generated UUID identifier, and a
    required ``ValueObject`` field accepts ``None``. An absent time field of
    an event-sourced aggregate or its entity stays unset, because an event
    sets it. Any other absent field takes its default or the value of its
    factory, and a required field with neither raises.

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
            or ``@computed`` field. Rebuild mode refuses every underscore key but the
            ``_version`` of an aggregate and the link name of a
            ``Reference``, and an absent value that it does not generate. One error holds every failed key, field check and
            nested value object invariant of the whole tree. After a refused
            underscore or ``init=False`` key, a stored ``_version`` of the
            wrong type, an absent value that rebuild mode does not generate
            or a failed nested build, the error also names each ``HasOne``
            or ``HasMany`` value of the wrong type among the values passed to
            the constructor. A class with its own ``__init__`` does not get
            these type errors. When the constructor call on the incomplete
            values raises an exception other than ``ValidationError``, such as
            a ``RuntimeError`` from a validator, the error leaves out the
            field checks of the outer class and keeps the rest. The invariants
            of an aggregate and its entities run only when all of those pass. The
            ``min_length``, ``max_length`` and ``validators`` rules of the
            aggregate's child entity fields run with them, and the error
            holds both failures. Create mode reports an omitted required
            child entity field with failed field checks too.
    """
    return build_from_dict(cls, data, rebuild=rebuild)
```

## can_transition_to

```
can_transition_to(field_name: str, target_value: Any) -> bool
```

Return whether the status field `field_name` can move to `target_value`.

The method returns `True` for a field that is not a status field or has no transitions map.

| RAISES                | DESCRIPTION                                |
| --------------------- | ------------------------------------------ |
| `IncorrectUsageError` | If field_name is not a field of the class. |

Example::

```
if order.can_transition_to("status", OrderStatus.SHIPPED):
    order.ship(tracking_number="ABC123")
```

Source code in `src/protean/core/entity.py`

```
def can_transition_to(self, field_name: str, target_value: Any) -> bool:
    """Return whether the status field ``field_name`` can move to ``target_value``.

    The method returns ``True`` for a field that is not a status field or
    has no transitions map.

    Raises:
        IncorrectUsageError: If ``field_name`` is not a field of the class.

    Example::

        if order.can_transition_to("status", OrderStatus.SHIPPED):
            order.ship(tracking_number="ABC123")
    """
    fields_dict = getattr(self.__class__, _FIELDS, {})
    if field_name not in fields_dict:
        raise IncorrectUsageError(
            f"{self.__class__.__name__} has no field `{field_name}`"
        )
    field_obj = fields_dict[field_name]
    if not isinstance(field_obj, ResolvedField):
        return True
    transitions = field_obj.transitions
    if transitions is None:
        return True

    current_value = getattr(self, field_name, None)
    if current_value is None:
        return True

    target = target_value.value if isinstance(target_value, Enum) else target_value
    current = (
        current_value.value if isinstance(current_value, Enum) else current_value
    )

    if current not in transitions:
        return False

    return target in transitions[current]
```

## raise\_

```
raise_(event: Any) -> None
```

Raise an event in the aggregate cluster.

The event is always registered on the aggregate root, wherever in the cluster it is raised. BaseAggregate overrides this method.

Source code in `src/protean/core/entity.py`

```
def raise_(self, event: Any) -> None:
    """Raise an event in the aggregate cluster.

    The event is always registered on the aggregate root, wherever in the
    cluster it is raised. BaseAggregate overrides this method.
    """
    if event.meta_.part_of != self._root.__class__:
        raise ConfigurationError(
            f"Event `{event.__class__.__name__}` is not associated with"
            f" aggregate `{self._root.__class__.__name__}`"
        )

    self._root.raise_(event)
```

## to_dict

```
to_dict() -> dict[str, Any]
```

Return the entity's data as a dictionary.

The dictionary leaves out `Reference` fields, which hold navigation. It includes a `ValueObject` field only when its value is not `None`.

Source code in `src/protean/core/entity.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the entity's data as a dictionary.

    The dictionary leaves out ``Reference`` fields, which hold navigation.
    It includes a ``ValueObject`` field only when its value is not
    ``None``.
    """
    result: dict[str, Any] = {}
    time_roles = set(time_role_fields(type(self)))
    for fname, field_obj in getattr(self, _FIELDS, {}).items():
        if isinstance(field_obj, Reference):
            continue

        # A time role of an event-sourced aggregate holds ``None`` before
        # its first event, and a read through the field would raise.
        value = (
            self.__dict__.get(fname)
            if fname in time_roles
            else _field_value(self, fname)
        )

        if isinstance(field_obj, ValueObject):
            # ``as_dict`` returns ``None`` only when the value object is
            # ``None``, so a value object with all defaults is included.
            dict_value = field_obj.as_dict(value)
            if dict_value is not None:
                result[fname] = dict_value
        elif isinstance(field_obj, Association):
            result[fname] = field_obj.as_dict(value)
        else:
            result[fname] = field_obj.as_dict(value)
    return result
```

## from_value_object

```
from_value_object(vo: BaseValueObject) -> Self
```

Build an entity from a value object.

A command or an event carries the values of an entity as a value object class that declares the same fields. The method turns such a value object back into an entity::

```
class OrderItemData(BaseValueObject):
    sku: str
    quantity: int

class PlaceOrder(BaseCommand, part_of=Order):
    items: list[OrderItemData]

items = [OrderItem.from_value_object(item) for item in command.items]
```

A `None` on an identifier or unique field is dropped, so an auto-generated identity field gets its default and passes validation. A `None` on a `timestamp` field is dropped, so the entity fills it from the domain clock. On an event-sourced aggregate, the entity takes no `timestamp` value from the value object, and the event whose `@apply` handler adds the entity sets it. These rules apply to a child in the value object too. An explicit `None` on any other field is kept. The entity takes the value object's value for an `init=False` field.

An entity with a `timestamp` field raises `IncorrectUsageError` until every class in its `part_of` chain is registered and `Domain.init()` has resolved each string in the chain.

Source code in `src/protean/core/entity.py`

```
@classmethod
def from_value_object(cls, vo: "BaseValueObject") -> Self:
    """Build an entity from a value object.

    A command or an event carries the values of an entity as a value object
    class that declares the same fields. The method turns such a value object
    back into an entity::

        class OrderItemData(BaseValueObject):
            sku: str
            quantity: int

        class PlaceOrder(BaseCommand, part_of=Order):
            items: list[OrderItemData]

        items = [OrderItem.from_value_object(item) for item in command.items]

    A ``None`` on an identifier or unique field is dropped, so an
    auto-generated identity field gets its default and passes validation.
    A ``None`` on a ``timestamp`` field is dropped, so the entity fills it
    from the domain clock. On an event-sourced aggregate, the entity takes
    no ``timestamp`` value from the value object, and the event whose
    ``@apply`` handler adds the entity sets it. These rules apply to a child
    in the value object too. An explicit ``None`` on any other field is
    kept. The entity takes the value object's value for an ``init=False``
    field.

    An entity with a ``timestamp`` field raises ``IncorrectUsageError``
    until every class in its ``part_of`` chain is registered and
    ``Domain.init()`` has resolved each string in the chain.
    """
    # The constructor's own check is too late here. ``init()`` on another
    # thread could resolve the chain after ``fill_generated_values`` checks
    # the cluster, and the entity would keep the value object's time.
    _refuse_unresolved_part_of(cls)
    data = vo.to_dict()
    fill_generated_values(cls, data)
    # The value object carries the values of an entity, ``init=False``
    # fields included, so the entity is rebuilt from them.
    return build_from_dict(cls, data, rebuild=True)
```

## __deepcopy__

```
__deepcopy__(memo: dict[int, Any] | None = None) -> BaseEntity
```

Copy the entity deeply, keeping its circular `_root` and `_owner` references.

Source code in `src/protean/core/entity.py`

```
@override
def __deepcopy__(self, memo: dict[int, Any] | None = None) -> "BaseEntity":
    """Copy the entity deeply, keeping its circular ``_root`` and ``_owner`` references."""
    # Pydantic's default ``__deepcopy__`` recurses without end on a back
    # reference in ``__pydantic_private__``. ``_root`` and ``_owner`` on an
    # aggregate root are such references.
    if memo is None:
        memo = {}

    existing: BaseEntity | None = memo.get(id(self))
    if existing is not None:
        return existing
    return self._deep_copy(memo)
```

## __copy__

```
__copy__() -> Self
```

Return a shallow copy with its own state and no root or owner.

The copy holds the same child entities, which keep their root and owner.

Source code in `src/protean/core/entity.py`

```
@override
def __copy__(self) -> Self:
    """Return a shallow copy with its own state and no root or owner.

    The copy holds the same child entities, which keep their root and owner.
    """
    copied = super().__copy__()
    # ``_set_root_and_owner`` would also detach the shared children.
    copied._root = None
    copied._owner = None
    copied._atomic_snapshots = []
    copied._open_writes = []
    # Event replay and an open ``atomic_change`` block reset these flags on
    # the source only.
    copied._disable_invariant_checks = False
    copied._replaying = False
    copied._state = self._state.copy()
    copied._temp_cache = AssociationCache(
        {name: changes.copy() for name, changes in self._temp_cache.items()}
    )
    # A shallow copy shares the field's lists, dicts and sets, which belong to
    # this entity, so a change through the copy would assign this entity.
    bind_fields(copied)
    return copied
```

## invariant

`@invariant.pre` and `@invariant.post` mark methods of an aggregate, an entity, a value object or a domain service. See [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md) for usage.

Decorators that mark a method as a pre or post invariant.

## pre

```
pre(func: Callable[..., Any] | None = None, *, code: DiagnosticCode | str | None = None) -> Callable[..., Any]
```

Mark a method as a pre-condition invariant.

Use it bare as `@invariant.pre`, or pass `code` to set the diagnostic code of a failure: `@invariant.pre(code=...)`. Without `code`, a failure in an aggregate, entity or domain service carries the default `INVARIANT_PRE_FAILED`.

Source code in `src/protean/core/entity.py`

```
@staticmethod
def pre(
    func: Callable[..., Any] | None = None,
    *,
    code: DiagnosticCode | str | None = None,
) -> Callable[..., Any]:
    """Mark a method as a pre-condition invariant.

    Use it bare as ``@invariant.pre``, or pass ``code`` to set the
    diagnostic code of a failure: ``@invariant.pre(code=...)``. Without
    ``code``, a failure in an aggregate, entity or domain service carries
    the default ``INVARIANT_PRE_FAILED``.
    """

    def decorate(f: Callable[..., Any]) -> Callable[..., Any]:
        return _mark_invariant(f, "pre", code)

    return decorate(func) if func is not None else decorate
```

## post

```
post(func: Callable[..., Any] | None = None, *, code: DiagnosticCode | str | None = None) -> Callable[..., Any]
```

Mark a method as a post-condition invariant.

Use it bare as `@invariant.post`, or pass `code` to set the diagnostic code of a failure: `@invariant.post(code=...)`. Without `code`, a failure in an aggregate, entity or domain service carries the default `INVARIANT_POST_FAILED`. A failure in a value object carries `VALUE_OBJECT_INVARIANT_FAILED`.

Source code in `src/protean/core/entity.py`

```
@staticmethod
def post(
    func: Callable[..., Any] | None = None,
    *,
    code: DiagnosticCode | str | None = None,
) -> Callable[..., Any]:
    """Mark a method as a post-condition invariant.

    Use it bare as ``@invariant.post``, or pass ``code`` to set the
    diagnostic code of a failure: ``@invariant.post(code=...)``. Without
    ``code``, a failure in an aggregate, entity or domain service carries
    the default ``INVARIANT_POST_FAILED``. A failure in a value object
    carries ``VALUE_OBJECT_INVARIANT_FAILED``.
    """

    def decorate(f: Callable[..., Any]) -> Callable[..., Any]:
        return _mark_invariant(f, "post", code)

    return decorate(func) if func is not None else decorate
```
