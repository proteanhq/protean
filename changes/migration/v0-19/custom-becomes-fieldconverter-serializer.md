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

Some rewritten fields need a change by hand, and their class raises `IncorrectUsageError`
until you make it. A finding at the field names the change.
[Custom types](../../reference/cli/upgrade.md#custom-types) lists each finding, and the errors that no
finding reports. The class raises those errors when it loads.

The command cannot tell that a class is an Enum or a value object when the class or its
base class comes from another package. Remove `converter=` and `serializer=` from a field
over such a type.

**The converter runs on fewer values.** Protean calls it only with a value that is
neither `None` nor an instance of the class. Protean 0.18 called the `PlainValidator`
function with an instance too, and with `None` when the field was required. Move a
check of an instance into `validators=[...]`.

The command leaves some calls unchanged, and exits `1`. One example is `Custom(list)`,
which states no item type.
[Custom fields left unchanged](../../reference/cli/upgrade.md#custom-fields-left-unchanged) lists each
call and the form to write.
