# ValueObject

Base class for value objects, immutable domain elements without identity, defined entirely by their attributes. Two value objects with the same attributes are considered equal.

Key methods:

- `replace(**kwargs)`: Create a copy with selected fields changed (see [Replacing Fields](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#replacing-fields))
- `to_dict()`: Return field values as a dictionary

See [Value Objects guide](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) for practical usage and [Value Objects concept](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) for design rationale.

Bases: `Element`, `ReadOnlyFields`, `OptionsMixin`

Base class for value objects, immutable domain elements without identity.

A value object is defined by its attribute values. Two value objects with the same attribute values are equal. Value objects are always embedded in aggregates or entities and cannot exist on their own. Setting an attribute after construction raises `IncorrectUsageError`.

Fields are declared with Python type annotations and optional `Field` constraints. A value object cannot hold an `identifier` or `unique` field, or an association (`HasOne`, `HasMany`).

Methods decorated with `@invariant.post` hold validation rules, checked after construction.

**Meta Options**

| Option            | Type             | Default | Description                                                                                                                                                                                                                 |
| ----------------- | ---------------- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False` | When `True`, the class is a base for other value objects, and creating an instance raises `NotSupportedError`.                                                                                                              |
| `part_of`         | `type` or `str`  | `None`  | The aggregate that owns this value object, as the class or its name. Optional. `protean ir show` lists the value object under this aggregate. `domain.init()` raises `ConfigurationError` when a name matches no aggregate. |
| `suppress_checks` | `tuple` of `str` | `()`    | Diagnostic codes that `protean check` does not report for this value object.                                                                                                                                                |

| PARAMETER  | DESCRIPTION                                                                             |
| ---------- | --------------------------------------------------------------------------------------- |
| `*args`    | Not accepted. A positional argument raises TypeError. **TYPE:** `Any` **DEFAULT:** `()` |
| `**kwargs` | Field values. **TYPE:** `Any` **DEFAULT:** `{}`                                         |

| RAISES      | DESCRIPTION                      |
| ----------- | -------------------------------- |
| `TypeError` | A positional argument is passed. |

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

## from_dict

```
from_dict(data: dict[str, Any], *, rebuild: bool = False) -> Self
```

Build an instance from `data` through the constructor.

Every field check and default fill runs as in the constructor. Each dict on a value object field, or in a list, set or dict of value objects, becomes an object of that value object class. A `from_dict` that the nested class overrides runs in create mode only. `data` and the dicts inside it stay unchanged.

Rebuild mode also takes `init=False` fields. It calls no `auto` generator and fills no time field, so it raises when a time field, or a copy of an entity's `auto()` field, is absent. The copy of an identifier or a unique field takes `None` instead. A time field copied from an event-sourced aggregate or its entity stays unset. Any other absent field takes its default or the value of its factory, and a required field with neither raises.

| PARAMETER | DESCRIPTION                                                                                        |
| --------- | -------------------------------------------------------------------------------------------------- |
| `data`    | The field values, keyed by field name. **TYPE:** `dict[str, Any]`                                  |
| `rebuild` | Whether data holds stored values, as to_dict() returns them. **TYPE:** `bool` **DEFAULT:** `False` |

| RETURNS | DESCRIPTION       |
| ------- | ----------------- |
| `Self`  | The new instance. |

| RAISES            | DESCRIPTION                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TypeError`       | data is not a dict.                                                                                                                                                                                                                                                                                                                                                                                                               |
| `ValidationError` | A value fails a check. Create mode also refuses a key that starts with an underscore or names an init=False field. Rebuild mode refuses every underscore key, and an absent value that it does not generate. One error holds the failures of the whole tree. It leaves out the field checks of the outer class when code of that class, such as a validator, raises anything other than ValidationError on the incomplete values. |

Source code in `src/protean/core/value_object.py`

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
    generator and fills no time field, so it raises when a time field, or a
    copy of an entity's ``auto()`` field, is absent. The copy of an
    identifier or a unique field takes ``None`` instead. A time field copied
    from an event-sourced aggregate or its entity stays unset. Any other
    absent field takes its default or the value of its factory, and a
    required field with neither raises.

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
            field. Rebuild mode refuses every underscore key, and an absent
            value that it does not generate. One error
            holds the failures of the whole tree. It leaves out the field
            checks of the outer class when code of that class, such as a
            validator, raises anything other than ``ValidationError`` on the
            incomplete values.
    """
    return build_from_dict(cls, data, rebuild=rebuild)
```

## replace

```
replace(**kwargs: Any) -> Self
```

Return a new value object with the given fields replaced.

Like `dataclasses.replace()`, the method copies the current field values, overlays `kwargs` and builds a new instance of the same class. The invariants run again on the new instance. Passing `field=None` sets the field to `None`. Only omitted fields keep their values. A key in `kwargs` that is not a declared field raises `IncorrectUsageError`. A key that is an `init=False` field raises `TypeError`, and so does a value that sets an `init=False` field of an embedded value object. An omitted `init=False` field keeps its value.

Source code in `src/protean/core/value_object.py`

```
def replace(self, **kwargs: Any) -> Self:
    """Return a new value object with the given fields replaced.

    Like ``dataclasses.replace()``, the method copies the current field
    values, overlays ``kwargs`` and builds a new instance of the same class.
    The invariants run again on the new instance. Passing ``field=None``
    sets the field to ``None``. Only omitted fields keep their values. A key
    in ``kwargs`` that is not a declared field raises
    ``IncorrectUsageError``. A key that is an ``init=False`` field raises
    ``TypeError``, and so does a value that sets an ``init=False`` field of
    an embedded value object. An omitted ``init=False`` field keeps its
    value.
    """
    fields = getattr(self, _FIELDS, {})
    unknown = set(kwargs) - set(fields)
    if unknown:
        raise IncorrectUsageError(
            f"Unknown field(s) for {type(self).__name__}: "
            + ", ".join(sorted(unknown))
        )

    refuse_init_false(type(self), kwargs)

    new_data: dict[str, Any] = {}
    for fname in fields:
        new_data[fname] = kwargs.get(fname, getattr(self, fname))

    # A dict in ``kwargs`` is new input, so the constructor builds it in
    # create mode.
    return build_from_dict(
        type(self), new_data, rebuild=True, new_keys=frozenset(kwargs)
    )
```

## to_dict

```
to_dict() -> dict[str, Any]
```

Return the field values as a dictionary.

Source code in `src/protean/core/value_object.py`

```
def to_dict(self) -> dict[str, Any]:
    """Return the field values as a dictionary."""
    result: dict[str, Any] = {}
    for fname, shim in getattr(self, _FIELDS, {}).items():
        result[fname] = shim.as_dict(getattr(self, fname, None))
    return result
```

______________________________________________________________________

# value_object_from_entity

Create a value object class whose fields mirror `entity_cls`.

Commands and events use the class to carry an entity's fields without a hand-copied field list.

| PARAMETER    | DESCRIPTION                                                                    |
| ------------ | ------------------------------------------------------------------------------ |
| `entity_cls` | The entity or aggregate class to project. **TYPE:** `type[Any]`                |
| `name`       | The generated class name. Defaults to {EntityName}ValueObject. **TYPE:** \`str |
| `exclude`    | Field names to leave out of the value object. **TYPE:** \`set[str]             |

| RAISES                | DESCRIPTION                                                                                                                      |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | A projected HasOne, HasMany or ValueObject field still names its target as a string, because the domain has not resolved it yet. |

Source code in `src/protean/core/value_object.py`

```
def value_object_from_entity(
    entity_cls: type[Any],
    name: str | None = None,
    exclude: set[str] | None = None,
) -> type[BaseValueObject]:
    """Create a value object class whose fields mirror ``entity_cls``.

    Commands and events use the class to carry an entity's fields without a
    hand-copied field list.

    Args:
        entity_cls: The entity or aggregate class to project.
        name: The generated class name. Defaults to ``{EntityName}ValueObject``.
        exclude: Field names to leave out of the value object.

    Raises:
        IncorrectUsageError: A projected ``HasOne``, ``HasMany`` or
            ``ValueObject`` field still names its target as a string, because
            the domain has not resolved it yet.
    """
    exclude = exclude or set()
    vo_name = name or f"{entity_cls.__name__}ValueObject"

    annotations: dict[str, Any] = {}
    namespace: dict[str, Any] = {}
    # ValueObjectList is lazily imported above; use Any in the annotation
    # to avoid referencing it at module-import time.
    association_descriptors: dict[str, Any] = {}
    model_field_info = getattr(entity_cls, "model_fields", {})
    time_roles = set(time_role_fields(entity_cls))

    for key, value in get_fields(entity_cls).items():
        if key in exclude or isinstance(value, Reference) or key.startswith("_"):
            continue

        if isinstance(value, (HasOne, HasMany)):
            association_descriptors[key] = _project_association(
                entity_cls, key, value, annotations, namespace
            )
        elif isinstance(value, ValueObjectField):
            _project_value_object_field(entity_cls, key, value, annotations, namespace)
            association_descriptors[key] = value
        elif isinstance(value, ResolvedField):
            finfo = model_field_info.get(key)
            if finfo:
                _project_resolved_field(
                    entity_cls,
                    key,
                    value,
                    finfo,
                    annotations,
                    namespace,
                    key in time_roles,
                )

    _make_identity_fields_optional(entity_cls, annotations, namespace)

    ns = {"__annotations__": annotations, **namespace, FRAMEWORK_BUILT: True}
    value_object_cls = type(vo_name, (BaseValueObject,), ns)
    setattr(value_object_cls, COPIED_FROM, entity_cls)

    cf = getattr(value_object_cls, _FIELDS, {})
    cf.update(association_descriptors)
    setattr(value_object_cls, _FIELDS, cf)

    return value_object_cls
```
