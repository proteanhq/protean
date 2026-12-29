# Field Types Guide

The annotation states the field's type, and `field()` states its rules. Each section below
names the annotation.

## Simple Fields

### `str`

**Purpose**: Text: names, codes, emails, descriptions, notes, HTML or Markdown content

**Parameters**:
- `max_length` (default: no limit): Maximum characters. State it for every short string
- `min_length`: Minimum characters
- `sanitize` (default: off; set `True` per field, or domain-wide via `[field_defaults] sanitize`): Clean unsafe HTML with `bleach.clean()`: it escapes disallowed tags and removes disallowed attributes and HTML comments

**Examples**:
```python
# With a maximum length
name: str = field(max_length=100)

# With a minimum and a maximum length
sku: str = field(min_length=8, max_length=20)

# Enum-like with choices
status: str | None = field(
    max_length=20, choices=["draft", "published", "archived"], default=None
)

# Identity field
order_id: str = field(identifier=True, max_length=36)
```

Leave `max_length` out for long text:

```python
description: str | None = None
content: str
```

A `str` field with no `| None` refuses an empty string. Pass `min_length=0` to accept one.

An aggregate, an entity or a projection needs a `max_length` on a `str` field with
`identifier=True` or `unique=True`. `auto(identifier=True)` needs none.

Check the format of an email or a phone number with `pattern` or a validator: see [Validation Strategies](validation.md).

### `int`

**Purpose**: Whole numbers: counts, quantities, ages, rankings, version numbers

**Parameters**:
- `min_value`: Minimum allowed value
- `max_value`: Maximum allowed value

**Examples**:
```python
# Positive count
view_count: int = field(min_value=0, default=0)

# Quantity with range
quantity: int = field(min_value=1, max_value=1000)

# Rating (1-5)
rating: int = field(min_value=1, max_value=5)
```

### `Decimal`

**Purpose**: Exact decimal numbers, stored as Python `decimal.Decimal`. Use it for money and
for any value where binary floating-point rounding is not acceptable.

**Parameters**:
- `precision`: Total number of digits. Needs `scale`.
- `scale`: Digits after the decimal point. Needs `precision`.
- `min_value`: Minimum allowed value
- `max_value`: Maximum allowed value

A field that sets only one of `precision` and `scale` raises `IncorrectUsageError`. MySQL,
MariaDB and SQL Server also refuse a field that sets neither and has a column of its own,
unless a custom database model declares the column's type. So declare both on a field of an aggregate, an entity, a
projection or an embedded value object.

**Examples**:
```python
from decimal import Decimal

# Price with minimum
price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))

# Balance that starts at zero
balance: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

The field turns the ints, floats and strings you pass into `decimal.Decimal` values. Do your
arithmetic with `decimal.Decimal` too: adding a `float` to a `Decimal` raises `TypeError`.
Import the annotation from the standard library: `from decimal import Decimal`.

**Note**: When an amount needs a currency, put both in a Money value object.

### `float`

**Purpose**: Approximate (binary floating-point) numbers: percentages, measurements,
coordinates. Use `Decimal` for money and for any value that needs exact decimal math.

**Parameters**:
- `min_value`: Minimum allowed value
- `max_value`: Maximum allowed value

**Examples**:
```python
# Percentage (0-100)
discount_percent: float = field(min_value=0.0, max_value=100.0, default=0.0)

# Temperature (can be negative)
temperature_celsius: float | None = field(
    min_value=-273.15, max_value=1000.0, default=None
)
```

### `bool`

**Purpose**: True/False flags. Use an Enum class or a `str` with `choices` when there are
more than two states.

**Examples**:
```python
is_active: bool = True
can_edit: bool
```

### `date`

**Purpose**: Date without time

**Examples**:
```python
from datetime import date

birth_date: date | None = None
expires_on: date
```

### `datetime`

**Purpose**: Date and time together: timestamps, scheduled times, deadlines with a time

**Examples**:
```python
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc)

# Created timestamp
created_at: datetime = field(default_factory=utc_now)

# Scheduled time
scheduled_at: datetime
```

## Entities, Value Objects and Links

[Child Entities, Value Objects and Links](associations.md) covers a field that holds a child
entity, a list of child entities, a value object, or the id of another aggregate.

## Identifiers

### `auto()`

**Purpose**: An identifier that Protean generates. `auto(identifier=True)` generates a UUID.
A sequence number is an `int` field with a `default_factory` that returns the next number, on
an aggregate with its own identifier.

**Examples**:
```python
# A generated identifier. A class that declares no identifier gets an added
# `id`, typed `str | int | UUID`, that Protean fills the same way.
order_id: str = auto(identifier=True)

# A sequence number. You write the function that returns the next number.
def next_invoice_number() -> int:
    raise NotImplementedError("Read the next number from your own counter")


invoice_number: int = field(default_factory=next_invoice_number, unique=True)
```

### `field(identifier=True)`

**Purpose**: An identifier that the caller passes: business identifiers (order_number, sku)
and natural keys, in place of the generated id

**Examples**:
```python
class Order(Aggregate):
    # A business identifier in place of the generated id
    order_number: str = field(identifier=True, max_length=50)

class Product(Aggregate, auto_add_id_field=False):
    # Adds no `id` field
    sku: str = field(identifier=True, max_length=50)
```

Value objects have no identity, so they take no identifier field.

## Collections

### `list[...]`

**Purpose**: List of simple values with no identity, such as tags or categories. Name an
entity in the annotation for objects with identity.

**Examples**:
```python
domain = Domain(name="ListFields")

class Article(Aggregate):
    title: str = field(max_length=200)

    # List of strings
    tags: list[str] = field(default_factory=list)

    # List of integers
    scores: list[int] = field(default_factory=list)

domain.init()

# Usage
with domain.domain_context():
    article = Article(title="Widgets", tags=["electronics", "gadgets", "new"])
```

### `dict[...]`

**Purpose**: Key-value pairs: metadata, configuration, flexible attributes. Define explicit
fields for structured data, and use a value object or an entity for a complex object.

**Examples**:
```python
from typing import Any

domain = Domain(name="DictFields")

class Gadget(Aggregate):
    name: str = field(max_length=100)
    metadata: dict[str, Any] = field(default_factory=dict)

domain.init()

# Usage
with domain.domain_context():
    gadget = Gadget(
        name="Widget",
        metadata={"color": "blue", "size": "medium", "weight": 1.5}
    )
```

## See Also

- [Validation Strategies](validation.md): Field validation options
- [Child Entities, Value Objects and Links](associations.md): Detailed relationship patterns
- [Common Mistakes](common-mistakes.md): Anti-patterns to avoid
- Complete examples in [assets/](../assets/)
