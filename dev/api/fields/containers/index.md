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
