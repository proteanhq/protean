---
section: true
order: 320
checklist: migrate-data
---
## `Custom` becomes `field(converter=..., serializer=...)` { #custom-becomes-fieldconverter-serializer }

Protean 0.19 removes `Custom`, so `from protean.fields import Custom` raises
`ImportError`. `protean upgrade` rewrites a `Custom` field as an annotation with
[`field(converter=..., serializer=...)`](../../reference/fields/custom-fields.md#converter-and-serializer):

```python
# fragment
# Before
class Product(Aggregate):
    brand = Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color, return_type=str)],
        required=True,
    )


# After
class Product(Aggregate):
    brand: Color = field(converter=parse_color, serializer=dump_color)
```

**The stored value changes.** Protean 0.18 stored and published the result of
`Color.to_dict()`, and never stored what `dump_color` returns. The new field stores
and publishes what `dump_color` returns. When the two differ, make `parse_color`
accept both forms, because the rows and events written before the upgrade keep the
old one.

**A `Custom` field over a value object is embedded.** Protean 0.18 stored
`origin = Custom(Address)` in one column. On a SQL database, that column holds a
pickled dictionary. The field now has one column for each field of `Address`, such as
`origin_city`. Unpickle the stored values and write them to the new columns.

### Pass the annotation to `run_custom_field_conformance`

`run_custom_field_conformance` takes the annotation and the `field()` call as two
arguments. Change each call by hand:

```python
# fragment
# Before
run_custom_field_conformance(
    Custom(
        Color,
        validators=[PlainValidator(parse_color)],
        serializers=[PlainSerializer(dump_color, return_type=str)],
        required=True,
    ),
    valid_input="#3366ff",
    expected=Color("#3366FF"),
    invalid_input="not-a-color",
)

# After
run_custom_field_conformance(
    Color,
    field(converter=parse_color, serializer=dump_color),
    valid_input="#3366ff",
    expected=Color("#3366FF"),
    invalid_input="not-a-color",
)
```

The [conformance reference](../../reference/testing/conformance.md#custom-field-conformance)
lists the arguments and the errors.

### Finish the rewrite by hand

The class of each of these rewritten fields raises `IncorrectUsageError` until you
change the field. A finding at the field names the change:

- a custom type with no `PlainValidator` or no `PlainSerializer`
- a lambda as the serializer, written in the call or assigned to a module-level name
- an undecorated module-level function with no return annotation as the serializer,
  unless it is an `async def` or a generator function
- a converter or a serializer on `int` or another type that needs neither, or on an
  Enum or a value object of the project

The command reports a missing return annotation for a serializer passed by name only
under the conditions that the
[`protean upgrade` reference](../../reference/cli/upgrade.md#custom-types) lists. One
condition is that a single module-level statement binds the name.

The command cannot tell that a class is an Enum or a value object when the class or
its base class comes from another package. The finding at the field then says so.
Remove `converter=` and `serializer=` from a field over such a type.

No finding reports a serializer that is decorated or comes from another module and has
no return annotation. No finding reports a named serializer function whose return
annotation Protean cannot store. The same holds for a bound, such as `min_value`, that
does not fit the return type. No finding reports an Enum whose values are not all `str`
or all `int` when a call such as `float("inf")` or a project function gives the values,
or when a method of the Enum assigns `_value_`. The class raises in each case.

**The converter runs on fewer values.** Protean calls it only with a value that is
neither `None` nor an instance of the class. Protean 0.18 called the `PlainValidator`
function with an instance too, and with `None` when the field was required. Move a
check of an instance into `validators=[...]`.

The command leaves these calls unchanged, and exits `1`:

- a call with an `AfterValidator`, a `BeforeValidator`, a `WrapValidator` or a
  `WrapSerializer`
- a unique or indexed field over a custom type with a serializer, unless the source
  shows that the serializer returns a scalar type other than `str`
- `Custom(list)`, `Custom(set)` or `Custom(dict)`, which states no item type
- `Custom(list[str])` or another type that is not the name of a class
- `Custom` over an entity, an aggregate or a class that extends `TypedDict`
- `Custom` over a name from `typing` or `pydantic`, such as `HttpUrl`
- `Custom` over a plain `Enum` whose literal values are not all `str` or all `int`,
  such as `0.5`, or `"a"` beside `1`, or with a value that calls a class such as
  `datetime` or `Decimal`. An Enum declared as `class Rate(float, Enum)`
  stays too. The command rewrites both when a method of the Enum assigns `_value_`
- a `Custom` call outside a class field statement, such as in a function that returns
  the field

The [`protean upgrade` reference](../../reference/cli/upgrade.md#custom-fields-left-unchanged)
gives the full rules for the calls that stay unchanged.
