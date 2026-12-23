# Simple fields

Field functions for common scalar types. Each one returns a `FieldSpec` and accepts keyword arguments for validation constraints such as `required`, `max_length`, `min_value` and `choices`. `auto()` is the exception: it takes the options of `field()` apart from `default` and `default_factory`, which raise `TypeError`, and returns a `field()` declaration.

See the [Simple Fields reference](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md) for examples and [Field Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md) for all available keyword arguments.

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

## Decimal

```
Decimal(min_value: Decimal | float | None = None, max_value: Decimal | float | None = None, precision: int | None = None, scale: int | None = None, **kwargs: Any) -> Decimal
```

Declare an exact decimal field that holds a `decimal.Decimal`.

Source code in `src/protean/fields/simple.py`

```
def Decimal(  # type: ignore[misc]
    min_value: decimal.Decimal | float | None = None,
    max_value: decimal.Decimal | float | None = None,
    precision: int | None = None,
    scale: int | None = None,
    **kwargs: Any,
) -> decimal.Decimal:
    """Declare an exact decimal field that holds a ``decimal.Decimal``."""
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
Auto(*, increment: Never = ..., identifier: bool = False, identity_strategy: str | None = None, identity_function: str | Callable[..., Any] | None = None, identity_type: str | None = None, **kwargs: Any) -> str
```

Declare a string field whose value the domain's identity settings generate.

Source code in `src/protean/fields/simple.py`

```
def Auto(  # type: ignore[misc]
    *,
    increment: Never = ...,
    identifier: bool = False,
    identity_strategy: str | None = None,
    identity_function: str | Callable[..., Any] | None = None,
    identity_type: str | None = None,
    **kwargs: Any,
) -> str:
    """Declare a string field whose value the domain's identity settings generate."""
    ...
```

______________________________________________________________________

## auto

```
auto(*, max_length: int | None = None, min_length: int | None = None, min_value: float | Decimal | None = None, max_value: float | Decimal | None = None, greater_than: float | Decimal | None = None, less_than: float | Decimal | None = None, precision: int | None = None, scale: int | None = None, pattern: str | None = None, choices: list[Any] | None = None, unique: bool = False, identifier: bool = False, sanitize: bool | None = None, validators: Iterable[Callable[..., Any]] = (), description: str = '', deprecated: str | dict[str, Any] | None = None, renamed_from: str | list[str] | tuple[str, ...] | None = None, init: bool = True, frozen: bool = False, error_messages: dict[str, str] | None = None, transitions: Mapping[Any, Sequence[Any]] | None = None) -> Any
```

Declare a field whose value comes from the domain's identity settings.

Source code in `src/protean/fields/simple.py`

```
def auto(  # type: ignore[misc]
    *,
    max_length: int | None = None,
    min_length: int | None = None,
    min_value: float | decimal.Decimal | None = None,
    max_value: float | decimal.Decimal | None = None,
    greater_than: float | decimal.Decimal | None = None,
    less_than: float | decimal.Decimal | None = None,
    precision: int | None = None,
    scale: int | None = None,
    pattern: str | None = None,
    choices: list[Any] | None = None,
    unique: bool = False,
    identifier: bool = False,
    sanitize: bool | None = None,
    validators: Iterable[Callable[..., Any]] = (),
    description: str = "",
    deprecated: str | dict[str, Any] | None = None,
    renamed_from: str | list[str] | tuple[str, ...] | None = None,
    init: bool = True,
    frozen: bool = False,
    error_messages: dict[str, str] | None = None,
    transitions: Mapping[Any, Sequence[Any]] | None = None,
) -> Any:
    """Declare a field whose value comes from the domain's identity settings."""
    ...
```

______________________________________________________________________

## Status

```
Status(enum_cls: type, *, transitions: dict[Any, Any] | None = None, **kwargs: Any) -> str
```

Declare a field that holds an Enum's value, with optional transition rules.

Source code in `src/protean/fields/simple.py`

```
def Status(  # type: ignore[misc]
    enum_cls: type,
    *,
    transitions: dict[Any, Any] | None = None,
    **kwargs: Any,
) -> str:
    """Declare a field that holds an Enum's value, with optional transition rules."""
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
