---
section: true
order: 170
checklist: migrate-data
---
## A `Decimal` field declares `precision` and `scale` together

PostgreSQL, MySQL, MariaDB and SQL Server read a column with a precision and no
scale as `NUMERIC(p, 0)`, so a field with only `precision=19` saved `10.55` as `11`
with no error. MySQL, MariaDB and SQL Server also give a `NUMERIC` column with no
precision a scale of 0. Protean 0.19 raises `IncorrectUsageError` for these
declarations:

| Declaration | Where it raises |
|---|---|
| A `Decimal` with only `precision` or only `scale` | When Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. The rule covers every element and every database. |
| A union of `Decimal` and another type, such as <code>Decimal &#124; int</code> | The same as the row above |
| `precision` or `scale` on a collection of `Decimal`, such as `list[Decimal]` with `field(precision=19)` | The same as the row above |
| A `Decimal` with neither, in a column of its own | When Protean builds the table's model on MySQL, MariaDB or SQL Server, unless a [custom database model](../change-state/database-models.md) declares the column's type |

Declare both numbers:

```python
# fragment
# Before
from protean.fields import Decimal


class Product(Aggregate):
    price = Decimal(precision=19, required=True)


# After
from decimal import Decimal

from protean.fields import field


class Product(Aggregate):
    price: Decimal = field(precision=19, scale=4)
```

`protean upgrade` leaves a `Decimal` call with only one of the two unchanged and
reports it. Add the missing number, then run the command again.

Remove both numbers from a union of several types. When the union has a column of
its own, MySQL, MariaDB and SQL Server then refuse it if `Decimal` is its first
type or if the column would be `INTEGER`. For such a union, declare the column's
type in a custom database model.

Remove both numbers from a collection. To limit each item, use a
[shared type](../../reference/fields/defining-fields.md#shared-field-types) that declares both
as the item type:

```python
# fragment
type Price = Annotated[Decimal, field(precision=19, scale=4)]


class Product(Aggregate):
    prices: list[Price]
```

### Who is affected

- **A declaration with one of the two**: Every element is affected, and so is a
  list item, a set item or a dict value. A field passes when it adds the number
  its [shared type](../../reference/fields/defining-fields.md#shared-field-types) leaves out.
- **A stored `Decimal` with neither, on MySQL, MariaDB or SQL Server**: The field
  belongs to an aggregate, an entity or a projection that has a table, or to a
  value object that one of them embeds. Each field of an embedded value object has
  a column of its own. A value object inside another value object is stored whole
  in one column, so its fields raise no error. An event-sourced aggregate and its
  entities have no table, so their fields raise no error. PostgreSQL stores a
  value with neither number exactly, and the declaration still works there.

The field of a command or an event, and a collection item, need neither.

### Choose the two numbers

`NUMERIC(19, 0)` holds 19 digits before the point, and `NUMERIC(19, 4)` holds 15.
Choose a `precision` that leaves room for the longest whole part you store.

Protean also checks both numbers when it loads a stored event. An event whose
value has more digits than the declaration allows fails to load with
`DeserializationError`. On an event, choose numbers that cover the events already
stored.

### Convert the column

Protean does not change an existing table. These statements change the `price`
column of a `product` table to 15 digits before the point and 4 after it. Check
the stored values against both limits first:

- **Digits before the point**: The column of an old `Decimal(precision=19)` holds
  19 of them, and a bare `NUMERIC` column on SQL Server holds 18. The statement
  fails when a stored value has more than 15. Raise the precision to fit, as in
  `NUMERIC(23, 4)`.
- **Digits after the point**: On PostgreSQL, the column of an old `Decimal(scale=4)`
  keeps every digit. The statement rounds `1.123456789` to `1.1235` and raises no
  error. Raise the scale to keep the digits.

=== "PostgreSQL"

    ```sql
    ALTER TABLE product ALTER COLUMN price TYPE NUMERIC(19, 4);
    ```

=== "MySQL and MariaDB"

    ```sql
    ALTER TABLE product MODIFY price DECIMAL(19, 4) NOT NULL;
    ```

=== "SQL Server"

    ```sql
    ALTER TABLE product ALTER COLUMN price NUMERIC(19, 4) NOT NULL;
    ```

On MySQL, MariaDB and SQL Server, the statement also sets the column's
nullability. Write `NULL` in place of `NOT NULL` for an optional field. On MySQL and
MariaDB, `MODIFY` also drops the column's `DEFAULT`, so repeat the `DEFAULT` in the
statement. SQL Server refuses to alter a column that a primary key, a `UNIQUE`
constraint or an index uses, so drop them first and create them again afterwards.

Digits that the database already rounded cannot be recovered from the column.
Restore them from another record of the value, such as a stored event.

### Regenerate the IR

On a `Decimal` field, the new number changes the IR, and `protean ir diff` reports
a breaking `field_type_changed`. The IR entry of a list, set or dict field holds
no `precision` or `scale` for its items. When the items use a shared type, the new
number changes that type's entry in `shared_types`, and `protean ir diff` reports
no breaking change for the collection field.

Regenerate `.protean/ir.json` with the command in the
[upgrade checklist](#upgrade-checklist).
