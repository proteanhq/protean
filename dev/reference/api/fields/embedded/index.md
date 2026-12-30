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
