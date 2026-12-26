# Custom Fields

Applies to: DDD · CQRS · Event Sourcing

A field can hold a class that is not one of the [legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types). There are two ways to declare it:

- **`field(converter=..., serializer=...)`**: you annotate the field with the class and pass two functions. One builds an instance, and the other returns the value Protean stores.
- **`Custom`**: you pass the class with Pydantic validators and serializers.

A plain annotation of such a class, with neither option, raises `IncorrectUsageError`. When the class only groups several values, declare a [value object](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) in its place.

## Converter and serializer

`CouponCode` is a plain dataclass. `parse_coupon` builds one from text, and `format_coupon` returns its text:

```
from dataclasses import dataclass


@dataclass(frozen=True)
class CouponCode:
    campaign: str
    percent: int


def parse_coupon(value: object) -> CouponCode:
    campaign, _, percent = str(value).partition("-")
    if not percent.isdigit():
        raise ValueError(f"{value!r} is not a coupon code such as 'SPRING-10'")
    return CouponCode(campaign, int(percent))


def format_coupon(coupon: CouponCode) -> str:
    return f"{coupon.campaign}-{coupon.percent}"
```

`field()` takes the two functions:

```
class Order(Aggregate):
    coupon: CouponCode | None = field(
        default=None, converter=parse_coupon, serializer=format_coupon
    )
```

`Order(coupon="SPRING-10")` holds `CouponCode("SPRING", 10)`. The database column holds the text `SPRING-10`, and so do `to_dict()`, events and other messages. Both `filter(coupon=CouponCode("SPRING", 10))` and `filter(coupon="SPRING-10")` find the order.

The class needs both options. The field's own `field()` sets them, or its [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) does, or each sets one of them.

Protean checks the two options when it creates the class. When the whole annotation is in quotes, as in `"CouponCode | None"`, and a name in it does not resolve yet, Protean checks them in `domain.init()`. Protean raises `IncorrectUsageError` if:

- only one of the two options is set,
- either option is set on a legal field type,
- either option is combined with `choices` or `identifier=True`,
- either option is not callable, or is an `async def` or a generator function,
- a quoted name inside an unquoted `Optional[...]` does not resolve, as in `Optional["CouponCode"]`. Protean raises this error when it creates the class,
- a mixin sets a plain default for a field whose converter comes from another base class. Set that default in the class body.

A subclass can replace the default of an inherited field with a plain value and no annotation, as in `coupon = "RUSH-10"`. The converter and the serializer stay. With Pydantic 2.13 or earlier, an instance of the class or `None` there raises `PydanticUserError`. Declare the field again in the subclass, with its annotation, both options and the new default.

Protean refuses these classes on a field that sets both options:

- an aggregate class or an entity class,
- `list`, `set`, `dict`, `tuple` or `frozenset`,
- a [Pydantic type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types), such as `HttpUrl`,
- an Enum with no members, or whose values are not all `str` or all `int`,
- a `TypedDict`, or a `Protocol` without `@runtime_checkable`.

### Converter

Protean calls the converter with a value that is not an instance of the class. An instance passes through unchanged. The converter never receives `None`: a `CouponCode | None` field keeps it, and a `CouponCode` field raises `ValidationError`.

- **Refused value:** raise `ValueError` in the converter. Protean raises `ValidationError` with the message under the field's name. It does the same when the converter returns an instance of another class.
- **`TypeError`:** Protean does not catch a `TypeError` from the converter.
- **Stored value:** Protean also calls the converter when it loads a record or reads an event. The converter must accept the stored type and its [JSON form](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms). The two forms differ for `Decimal`, `date`, `datetime`, `time`, `timedelta`, `bytes` and `UUID`.

The database and the position of the value set the form the converter receives. For a serializer that returns a `date`:

| Where the value is held                                      | Form the converter receives |
| ------------------------------------------------------------ | --------------------------- |
| A field on PostgreSQL or SQLite                              | a `date`                    |
| A field on Elasticsearch                                     | the text `"2026-01-31"`     |
| A `dict` value on SQLite                                     | the text `"2026-01-31"`     |
| A `list` or `set` item on SQLite                             | the text `"2026-01-31"`     |
| A field of a value object in a `list[ValueObject]` on SQLite | the text `"2026-01-31"`     |
| An event or another message                                  | the text `"2026-01-31"`     |

The memory database returns a `UUID` as text.

### Serializer

The serializer takes an instance and returns the value to store. Its return annotation names the stored type, and Protean creates the column and the IR type from it. The annotation is one of these:

- a scalar type: `str`, `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `time`, `timedelta`, `bytes` or `UUID`,
- a free-form JSON form: `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or `dict[str, Any] | list[Any]`.

Protean raises `IncorrectUsageError` if the serializer has no return annotation or names another type. Declare every type that the serializer's annotations name before the class that holds the field.

Protean checks each value the serializer returns against the annotation, when it saves a record, writes an event or runs `to_dict()`. A value that does not fit the annotation raises `IncorrectUsageError`, which names the serializer. A `-> str` serializer that returns `None` raises it, and so does a `-> int` serializer that returns `"5"`. A `-> float` serializer can return an `int` or a `Decimal`, and Protean stores it as a `float`. When the field sets `min_value`, `max_value`, `greater_than` or `less_than`, the check also runs when the field takes a value.

Some return types have a further rule or limit:

- **`datetime`:** Protean reads a naive value as UTC and converts an aware value to UTC.
- **`time`:** Protean refuses a value with a UTC offset.
- **Free-form JSON:** Protean refuses a value that JSON cannot hold, such as a NaN.
- **`bytes`:** a SQL database stores it in a [binary column](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#column-type-of-a-bytes-field), which MySQL, MariaDB and SQL Server refuse as a key.
- **`Decimal`:** MySQL, MariaDB and SQL Server refuse a field that has a column of its own, unless a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the column's type.

A serializer can return an empty value, such as `""`, `[]` or `{}`. Protean stores the empty value, on a required field too. To refuse an empty value, raise `ValueError` in the converter.

### Other options

`min_value`, `max_value`, `greater_than` and `less_than` limit the value the serializer returns, when it returns an `int`, a `float` or a `Decimal`. The field refuses `max_length`, `min_length`, `pattern`, `sanitize`, `precision` and `scale`. Check those rules in the converter.

On a concrete aggregate, entity or projection, a field whose serializer returns `str` raises `IncorrectUsageError` when it sets `unique=True` or is a key field of an `Index`. Hold the key in a separate `str` field with a `max_length`. The [`include`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) option of an `Index` accepts the converted field.

### Collections

A [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) that sets both options is legal alone, as the item of a `list` or `set`, and as the value of a `dict`:

```
from typing import Annotated

type Coupon = Annotated[
    CouponCode, field(converter=parse_coupon, serializer=format_coupon)
]


class Customer(Aggregate):
    welcome_coupon: Coupon
    unused_coupons: list[Coupon] = field(default_factory=list)
```

`Customer(welcome_coupon="HELLO-5", unused_coupons=["SPRING-10"])` holds a `CouponCode` in each place. `list[CouponCode]` raises `IncorrectUsageError`, because the options of the collection's own `field()` do not reach its items.

The class of a `set` item must be hashable, as a frozen dataclass is. When the serializer returns the same value for two items of a `set`, `to_dict()` lists that value once.

When the serializer of a `list` or `set` item returns a `dict` or a `list`, PostgreSQL holds the field in a `JSON` column. The `any`, `overlap` and `contains` lookups on that field then raise `NotImplementedError` on every database. Return a scalar, such as `str`, to filter by item.

## `Custom`

`Custom` builds a field from a class and the Pydantic objects that parse a raw value into it and render it back. Protean adds those objects to the field pipeline that every built-in field uses.

## Signature

```
# fragment
Custom(python_type, *, validators=(), serializers=(), **constraints)
```

- **`python_type`**: the field's Python type (any class).
- **`validators`**: the Pydantic validators that parse a raw value into the type. An arbitrary class has no Pydantic schema on its own, so supply at least a `PlainValidator` that builds an instance. Add an `AfterValidator` to run a check after the parse (this is the "validators" stage of the order below).
- **`serializers`**: the Pydantic serializers (for example `PlainSerializer`) that render an instance back to a plain value for `model_dump`.
- **`**constraints`**: the usual field constraints (`required`, `default`, `unique`, `description`, `min_value`/`max_value`, and so on), passed straight to the field.

## A worked example

A `Color` type stored as a `#RRGGBB` hex string. It parses a raw string into a `Color`, and implements `to_dict()` so it round-trips through persistence and events:

```
import re


class Color:
    """An RGB color stored as a ``#RRGGBB`` hex string."""

    __slots__ = ("hex",)

    def __init__(self, value: str) -> None:
        normalized = str(value).upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", normalized):
            raise ValueError(f"{value!r} is not a '#RRGGBB' hex color")
        self.hex = normalized

    def to_dict(self) -> str:
        # ResolvedField.as_dict() calls this on the persistence and event path,
        # so the stored form is a plain string that round-trips.
        return self.hex

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Color) and other.hex == self.hex

    def __hash__(self) -> int:
        return hash(self.hex)

    def __repr__(self) -> str:
        return f"Color({self.hex!r})"


def parse_color(value: object) -> Color:
    """Parse a raw value into a Color, accepting an existing Color unchanged."""
    if isinstance(value, Color):
        return value
    return Color(value)  # type: ignore[arg-type]
```

Declare the field with `Custom`, passing the parser and serializer the type needs:

```
from pydantic import PlainSerializer, PlainValidator

from protean.fields import Custom, String


class Palette(Aggregate, fact_events=True):
    name: String(required=True)
    brand: Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda color: color.hex, return_type=str)],
        required=True,
    )
```

`brand` now behaves like any other field: `Palette(name="sky", brand="#3366ff")` parses the string into a `Color`, and `brand=Color("#3366FF")` passes an existing instance straight through.

## The validation order is guaranteed

A field runs its checks in a fixed order, and `Custom` inherits it unchanged:

1. **empty**: an optional field left unset resolves to its default, or to `None` when it has none, and short-circuits here. The parser is never asked to build an instance out of nothing.
1. **cast**: the value is parsed into the type. For `Custom`, this is the `PlainValidator` you supplied.
1. **validators**: post-cast checks run on the parsed value. For `Custom`, these are any `AfterValidator` objects you passed in `validators`.

So an `AfterValidator` always sees a parsed instance, never a raw value, and a missing optional value never reaches your parser.

`Custom` rejects `choices`

Passing `choices` to `Custom` raises `IncorrectUsageError` at declaration. A choice set makes Protean replace the field's type with a `Literal` of the choice values. That replacement would discard your custom type, so the field would store the raw primitive and your parser would never run. `Custom` is for a type that parses and validates, not for a closed vocabulary of primitive values. For that, use `String(choices=...)` or `Status`.

## The serialization boundary adapters read

Adapters and the persistence and event paths do not read your Pydantic serializer. They read `ResolvedField.as_dict`, which turns a stored value into a JSON-compatible form. `as_dict` calls a value's `to_dict()` when it has one, so **implement `to_dict()` on your type** and the field round-trips through save, reload, and event replay. The `serializers` you pass to `Custom` cover Pydantic's own `model_dump`; `to_dict()` covers Protean's persistence.

The value your `to_dict()` returns must be something your parser accepts back. In the example, `to_dict()` returns the hex string and `parse_color` accepts a hex string, so a `Color` saved as `"#3366FF"` reloads as the same `Color`.

That serialized form is what the store holds, so it is also what a query compares against. Protean serializes a custom value in a filter the same way, so both `filter(brand=Color("#3366FF"))` and `filter(brand="#3366FF")` find the record. For the same reason, `unique=True` catches a duplicate.

The generated schemas (JSON Schema, Avro, Protobuf) read the field's Python type. A custom field over a primitive is typed as that primitive: `Custom(int, ...)` is an integer. A custom field over a class of your own is typed as a string, because Protean cannot know what your `to_dict()` returns. So if you publish schemas, have `to_dict()` return a string, as the `Color` example does.

## Prove your field with the conformance suite

Protean ships a reusable check your `Custom` field can run against itself. Give it the field, a raw value that should parse, the value it should parse to, and a raw value it should reject:

```
from pydantic import PlainSerializer, PlainValidator

from protean.fields import Custom
from protean.integrations.pytest.custom_field_conformance import (
    run_custom_field_conformance,
)


def test_color_field_conformance():
    field = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(lambda c: c.hex, return_type=str)],
        required=True,
    )
    run_custom_field_conformance(
        field,
        valid_input="#3366ff",
        expected=Color("#3366FF"),
        invalid_input="not-a-color",
    )
```

The harness declares a throwaway aggregate carrying the field, then asserts the whole contract: the validation order, the `ResolvedField` reflection, and a serialize, persist, reload, and event-replay round-trip. See [Conformance testing](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md) for details.
