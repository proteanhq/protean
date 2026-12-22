# Custom Fields

Applies to: DDD · CQRS · Event Sourcing

`Custom` builds a field over a Python type that Protean has no built-in factory for. Use it when the type still needs Protean's field support: `required`, a default, constraints, or adapter mapping. You supply the type and the Pydantic objects that parse a raw value into it and render it back. Protean then adds those objects to the field pipeline that every built-in field uses.

A plain annotation of a type outside the [legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types) raises `IncorrectUsageError`, so a field over such a type needs `Custom` or a value object.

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
