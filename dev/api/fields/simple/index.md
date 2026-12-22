# Simple fields

Factory functions that return `FieldSpec` instances for common scalar types. Each factory accepts keyword arguments for validation constraints like `required`, `max_length`, `min_value`, `choices`, etc.

See [Simple Fields reference](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md) for a summary table and [Field Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md) for all available keyword arguments.

## String

```
String(max_length: int = 255, min_length: int | None = None, sanitize: bool | None = None, **kwargs: Any) -> str
```

Declare a string field.

Source code in `src/protean/fields/simple.py`

```
def String(  # type: ignore[misc]
    max_length: int = 255,
    min_length: int | None = None,
    sanitize: bool | None = None,
    **kwargs: Any,
) -> str:
    """Declare a string field."""
    ...
```

______________________________________________________________________

## Text

```
Text(sanitize: bool | None = None, **kwargs: Any) -> str
```

Declare a string field with no length limit.

Source code in `src/protean/fields/simple.py`

```
def Text(sanitize: bool | None = None, **kwargs: Any) -> str:  # type: ignore[misc]
    """Declare a string field with no length limit."""
    ...
```

______________________________________________________________________

## Integer

```
Integer(min_value: int | None = None, max_value: int | None = None, **kwargs: Any) -> int
```

Declare an integer field.

Source code in `src/protean/fields/simple.py`

```
def Integer(  # type: ignore[misc]
    min_value: int | None = None,
    max_value: int | None = None,
    **kwargs: Any,
) -> int:
    """Declare an integer field."""
    ...
```

______________________________________________________________________

## Float

```
Float(min_value: float | None = None, max_value: float | None = None, **kwargs: Any) -> float
```

Declare a floating-point field.

Source code in `src/protean/fields/simple.py`

```
def Float(  # type: ignore[misc]
    min_value: float | None = None,
    max_value: float | None = None,
    **kwargs: Any,
) -> float:
    """Declare a floating-point field."""
    ...
```

______________________________________________________________________

## Boolean

```
Boolean(**kwargs: Any) -> bool
```

Declare a boolean field.

Source code in `src/protean/fields/simple.py`

```
def Boolean(**kwargs: Any) -> bool:  # type: ignore[misc]
    """Declare a boolean field."""
    ...
```

______________________________________________________________________

## Date

```
Date(**kwargs: Any) -> date
```

Declare a `datetime.date` field.

Source code in `src/protean/fields/simple.py`

```
def Date(**kwargs: Any) -> datetime.date:  # type: ignore[misc]
    """Declare a ``datetime.date`` field."""
    ...
```

______________________________________________________________________

## DateTime

```
DateTime(**kwargs: Any) -> datetime
```

Declare a `datetime.datetime` field.

Source code in `src/protean/fields/simple.py`

```
def DateTime(**kwargs: Any) -> datetime.datetime:  # type: ignore[misc]
    """Declare a ``datetime.datetime`` field."""
    ...
```

______________________________________________________________________

## Identifier

```
Identifier(identifier: bool = False, **kwargs: Any) -> str
```

Declare a UUID-like string field.

Source code in `src/protean/fields/simple.py`

```
def Identifier(identifier: bool = False, **kwargs: Any) -> str:  # type: ignore[misc]
    """Declare a UUID-like string field."""
    ...
```

______________________________________________________________________

## Auto

```
Auto(increment: bool = False, identifier: bool = False, identity_strategy: str | None = None, identity_function: str | Callable[..., Any] | None = None, identity_type: str | None = None, **kwargs: Any) -> str
```

Declare an auto-generated field for an identity or an auto-increment sequence.

Source code in `src/protean/fields/simple.py`

```
def Auto(  # type: ignore[misc]
    increment: bool = False,
    identifier: bool = False,
    identity_strategy: str | None = None,
    identity_function: str | Callable[..., Any] | None = None,
    identity_type: str | None = None,
    **kwargs: Any,
) -> str:
    """Declare an auto-generated field for an identity or an auto-increment sequence."""
    ...
```

______________________________________________________________________

## Custom

```
Custom(python_type: type[T], *, validators: Iterable[Any] = (), serializers: Iterable[Any] = (), **constraints: Any) -> T
```

Declare a field over a custom Python type.

Source code in `src/protean/fields/simple.py`

```
def Custom[T](  # type: ignore[misc]
    python_type: type[T],
    *,
    validators: Iterable[Any] = (),
    serializers: Iterable[Any] = (),
    **constraints: Any,
) -> T:
    """Declare a field over a custom Python type."""
    ...
```
