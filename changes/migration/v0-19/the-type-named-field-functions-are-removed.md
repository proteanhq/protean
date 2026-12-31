---
section: true
checklist: migrate-data
---
## The type-named field functions are removed

`protean.fields` no longer exports the functions that name a type, the association
fields, `Field` or `FieldBase`. Importing one raises `ImportError`. The modules
`protean.fields.simple` and `protean.fields.containers` are gone too. Import `auto`
from `protean.fields`.

Declare each field with a type annotation. `field()` states its rules.
[`protean upgrade`](../../reference/cli/upgrade.md#field-declarations) rewrites the
declarations in a class body:

```shell
protean upgrade src/
```

The command rewrites every form in this table apart from `Field` and `FieldBase`:

| Before | After |
| --- | --- |
| `name = String(max_length=50, required=True)` | `name: str = field(max_length=50)` |
| `note = Text()` | <code>note: str &#124; None = None</code> |
| `quantity = Integer()` | <code>quantity: int &#124; None = None</code> |
| `weight = Float()` | <code>weight: float &#124; None = None</code> |
| `price = Decimal(precision=10, scale=2)` | <code>price: decimal.Decimal &#124; None = field(precision=10, scale=2, default=None)</code> |
| `paid = Boolean(default=False)` | `paid: bool = False` |
| `due = Date()` | <code>due: datetime.date &#124; None = None</code> |
| `placed_at = DateTime()` | <code>placed_at: datetime.datetime &#124; None = None</code> |
| `created_at = DateTime(auto_now_add=True)` | `created_at: datetime.datetime = timestamp(on="create")` |
| `updated_at = DateTime(auto_now=True)` | `updated_at: datetime.datetime = timestamp(on="save")` |
| `tags = List(content_type=String)` | `tags: list[str] = field(default_factory=list)` |
| `entries = List(pickled=True)` | `entries: list[Any] = field(default_factory=list)` |
| `details = Dict()` | <code>details: dict[str, Any] &#124; list[Any] = field(default_factory=dict)</code> |
| `status = Status(OrderStatus, default=OrderStatus.DRAFT)` | `status: OrderStatus = OrderStatus.DRAFT` |
| `line_id = Auto(identifier=True)` | `line_id: str = auto(identifier=True)` |
| `external_id = Identifier()` | <code>external_id: str &#124; None = None</code> |
| `lines = HasMany("OrderLine")` | `lines: list["OrderLine"] = field(default_factory=list)` |
| `invoice = HasOne("Invoice")` | <code>invoice: "Invoice &#124; None" = None</code> |
| `order = Reference(Order)` on a child of `Order` | Deleted. `Order.lines` adds the link and the parent object to the child. |
| `customer = Reference(Customer)` | <code>customer_id: str &#124; None = None</code> |
| `class Money(Field)` | [`field(converter=..., serializer=...)`](../../reference/fields/custom-fields.md#converter-and-serializer) on an annotation of the value's own type |
| `isinstance(value, FieldBase)` | [`declared_fields()`](../domain-definition/fields.md) from `protean.utils.reflection`, which returns the fields of an element |

`field()` takes no `auto_now` or `auto_now_add` argument. Passing one raises `TypeError`.

The IR drops both keys, and the v0.5.0 schema does not declare them. The entry of a
`timestamp()` field carries `timestamp`, with the value `"create"` or `"save"`. Update
each tool that reads `auto_now` or `auto_now_add` from the IR.

Change these uses by hand:

- **`Date(auto_now_add=True)` and `Date(auto_now=True)`**: The command writes
  `timestamp()`, which fits only a `datetime.datetime` annotation and raises
  `IncorrectUsageError` on a `datetime.date`. For `auto_now_add`, declare the field with
  `field(default_factory=...)`. For `auto_now`, set the date in the method that
  changes the aggregate.
- **`DateTime(auto_now=True)` on a command, an event or a value object**: The command
  writes `timestamp(on="save")`, which raises `IncorrectUsageError` there, because the
  object is never saved again. Write `timestamp(on="create")`.
- **A subclass of `Field`, and each use of `FieldBase`**: Write the form in the table.
  The command lists the import as `OLD_FIELD_IMPORT`, from `protean.fields` or from
  `protean.fields.base`. For a module that the file imports at its top level, it
  lists each use through the module, such as `fields.Field`.
- **Any other use of a removed name, such as `isinstance(value, HasMany)`**: Remove the
  use and the import. The command lists the import. For a module that the file imports
  at its top level, it lists each use through the module, such as `fields.HasMany`.
  Search for the uses that
  [the command does not list](../../reference/cli/upgrade.md#limits-of-old_field_import),
  such as a use through a module that a function imports.
- **A field function outside a class body, such as `KEY = String(max_length=36)`**:
  Declare a [shared field type](../../reference/fields/defining-fields.md#shared-field-types) and annotate
  each field with it. The command lists the call as left unchanged.
