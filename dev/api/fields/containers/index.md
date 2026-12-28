# Container fields

List and Dict fields for collection-typed attributes on domain elements.

See [Container Fields reference](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md) for usage examples.

## List

```
List(content_type: Any = None, **kwargs: Any) -> list[Any]
```

Declare a list field.

Source code in `src/protean/fields/containers.py`

```
def List(  # type: ignore[misc]
    content_type: Any = None, **kwargs: Any
) -> list[Any]:
    """Declare a list field."""
    ...
```

______________________________________________________________________

## Dict

```
Dict(value_type: Any = None, **kwargs: Any) -> dict[str, Any]
```

Declare a dict or JSON field.

Source code in `src/protean/fields/containers.py`

```
def Dict(  # type: ignore[misc]
    value_type: Any = None, **kwargs: Any
) -> dict[str, Any]:
    """Declare a dict or JSON field."""
    ...
```

______________________________________________________________________

## ValueObjectList

Internal

`ValueObjectList` is an internal helper, and it can change in any release. Declare a list of value objects with `List`. See [Stable Surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md).

Bases: `Field`

A list of primitive values or of value objects.

| PARAMETER      | DESCRIPTION                                                                                      |
| -------------- | ------------------------------------------------------------------------------------------------ |
| `content_type` | A primitive item type, or a ValueObject descriptor for a list of value objects. **TYPE:** \`type |
| `pickled`      | Whether the list is pickled when stored. **TYPE:** `bool` **DEFAULT:** `False`                   |
| `**kwargs`     | Options passed on to Field. **TYPE:** `Any` **DEFAULT:** `{}`                                    |

| RAISES            | DESCRIPTION                           |
| ----------------- | ------------------------------------- |
| `ValidationError` | content_type is not a supported type. |

Source code in `src/protean/fields/basic.py`

```
def __init__(
    self,
    content_type: type | ValueObject = str,
    pickled: bool = False,
    **kwargs: Any,
) -> None:
    if content_type not in _SUPPORTED_CONTENT_TYPES and not isinstance(
        content_type, ValueObject
    ):
        raise ValidationError({"content_type": ["Content type not supported"]})
    self.content_type = content_type
    self.pickled = pickled

    super().__init__(**kwargs)
```

## as_dict

```
as_dict(value: Any) -> Any
```

Return the list in a JSON-compatible form.

A value object item becomes a dict. A date or datetime item becomes a string. An empty date or datetime item becomes `None`. An unset field gives `None`.

Source code in `src/protean/fields/basic.py`

```
@override
def as_dict(self, value: Any) -> Any:
    """Return the list in a JSON-compatible form.

    A value object item becomes a dict. A date or datetime item becomes a string.
    An empty date or datetime item becomes ``None``. An unset field gives
    ``None``.
    """
    if value is None:
        return None

    if isinstance(self.content_type, ValueObject):
        return [self.content_type.as_dict(item) for item in value]

    if self.content_type in (datetime.date, datetime.datetime):
        return [str(item) if item else None for item in value]

    return list(value)
```
