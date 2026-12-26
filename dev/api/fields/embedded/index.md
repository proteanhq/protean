# ValueObject field

Field descriptor for embedding value objects within aggregates or entities.

Bases: `Field`

A field that embeds a value object in an entity.

The entity holds the value object itself. The database stores each field of the value object in its own column, named `<field>_<value object field>` unless the value object field sets `referenced_as`.

| PARAMETER          | DESCRIPTION                                                                                      |
| ------------------ | ------------------------------------------------------------------------------------------------ |
| `value_object_cls` | The value object class, or its name as a string for the domain to resolve later. **TYPE:** \`str |
| `*args`            | Options passed on to Field. **TYPE:** `Any` **DEFAULT:** `()`                                    |
| `**kwargs`         | Options passed on to Field. **TYPE:** `Any` **DEFAULT:** `{}`                                    |

| RAISES                | DESCRIPTION                                   |
| --------------------- | --------------------------------------------- |
| `IncorrectUsageError` | value_object_cls is not a value object class. |

Source code in `src/protean/fields/embedded.py`

```
def __init__(
    self,
    value_object_cls: "str | type",
    *args: Any,
    **kwargs: Any,
) -> None:
    super().__init__(*args, **kwargs)

    self._value_object_cls: type[BaseValueObject] | str = (
        value_object_cls
        if isinstance(value_object_cls, str)
        else self._validate_value_object_cls(value_object_cls)
    )

    self._embedded_fields: dict[str, _ShadowField] = {}
```

## value_object_cls

```
value_object_cls: type[BaseValueObject] | str
```

Return the value object class, or its name until the domain resolves it.

## embedded_fields

```
embedded_fields: dict[str, _ShadowField]
```

Return the shadow fields, keyed by value object field name.

## get_shadow_fields

```
get_shadow_fields() -> list[tuple[str | None, _ShadowField]]
```

Return `(column name, shadow field)` pairs, one per stored column.

Source code in `src/protean/fields/embedded.py`

```
def get_shadow_fields(self) -> list[tuple[str | None, _ShadowField]]:
    """Return ``(column name, shadow field)`` pairs, one per stored column."""
    return [
        (field.attribute_name, field) for field in self.embedded_fields.values()
    ]
```

______________________________________________________________________

# ValueObjectFromEntity field

Field descriptor that auto-generates a value object from an entity class. Convenience wrapper over `value_object_from_entity()` for inline use in commands and events.

Bases: `ValueObject`

A value object field whose class is derived from an entity class.

`value_object_from_entity()` builds the value object class when the class body runs. The caller writes no value object class::

```
class PlaceOrder(BaseCommand):
    items: List(content_type=ValueObjectFromEntity(OrderItem))
```

| PARAMETER    | DESCRIPTION                                                              |
| ------------ | ------------------------------------------------------------------------ |
| `entity_cls` | The entity class to derive the value object class from. **TYPE:** `type` |
| `**kwargs`   | Options passed on to ValueObject. **TYPE:** `Any` **DEFAULT:** `{}`      |

| RAISES                | DESCRIPTION                                                                                                                      |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `IncorrectUsageError` | A projected HasOne, HasMany or ValueObject field of entity_cls still names its target as a string. Pass the target class itself. |

Source code in `src/protean/fields/embedded.py`

```
def __init__(self, entity_cls: type, **kwargs: Any) -> None:
    from protean.core.value_object import value_object_from_entity  # noqa: PLC0415

    vo_cls = value_object_from_entity(entity_cls)
    super().__init__(value_object_cls=vo_cls, **kwargs)
```

______________________________________________________________________

# value_object_from_entity

Utility function that creates a `ValueObject` subclass mirroring an entity's fields. See the [Value Objects guide](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects) for usage patterns.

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
