---
section: true
order: 190
checklist: migrate-data
---
## A free-form list is a `JSON` column on PostgreSQL

A free-form list is a list field that declares no item type: `list[Any]` or
`list[dict[str, Any]]`, with or without `| None`. The
PostgreSQL adapter used to store it in a `VARCHAR[]` or `TEXT[]` column. The
column turned every item into text, so `[1, 2]` read back as `['1', '2']` and
`[True]` as `['true']`. A list that mixed types, or held dicts, failed at
save. The adapter now stores a free-form list in a
[`JSON` column](../../reference/adapters/database/postgresql.md#capabilities), and
[each item loads with its own type](../../reference/fields/container-fields.md#items-with-no-type).
A list that declares its item type, such as `list[str]`, keeps its `ARRAY` column.

The `any`, `overlap` and `contains` lookups now
[raise `NotImplementedError` on a free-form list](../../reference/adapters/database/memory.md#list-lookups),
on every adapter. Before, each adapter compared the items in its own way. SQLite raised
`AttributeError` for `any` and `overlap`, and ran `contains` as a substring match on the
stored text.

On PostgreSQL, `exact` with a collection, `in`, a comparison lookup such as `gt`, a text
lookup, a sort and an `Index` on a free-form list
[fail on the `JSON` column](../../reference/adapters/database/postgresql.md#lists-with-no-item-type).
`isnull`, and `exact` with `None`, work on it.
On every database, [a list field cannot be unique](#a-list-or-set-field-cannot-be-unique).

A list field with a default, set to `None`, is now saved as
[SQL `NULL`](../../reference/fields/container-fields.md#none-in-a-json-list) in a JSON column. SQLite,
MySQL and MariaDB keep each list field in a JSON column, `list[str] | None = None`
included. On these three databases, a row saved earlier holds the JSON value `null` instead, and `isnull=True` does
not find it.

### Who is affected

- **A PostgreSQL table with a free-form list column**: The table keeps its
  array column until you convert it. Protean still reads the column, and a
  save raises `TransactionError` caused by a `DatatypeMismatch` error.
- **A filter with `any`, `overlap` or `contains` on a free-form list**: The
  filter raises `NotImplementedError` on every adapter.
- **A sort on a free-form list on PostgreSQL, or a filter on one other than `isnull` and
  `exact` with `None`**: The call raises `NotImplementedError` or a database error.
- **A free-form list in an `Index` on PostgreSQL**: Creating the table fails, and
  so does converting the column.
- **An `isnull=True` filter on a list saved as `None` on SQLite, MySQL or
  MariaDB**: Rows saved before the upgrade do not match.

### How to migrate

Convert each free-form list column on PostgreSQL to `json`:

```sql
ALTER TABLE <table> ALTER COLUMN <column> TYPE json USING to_json(<column>);
```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call that changes the column type to `postgresql.JSON`.
PostgreSQL cannot cast an array to `json` on its own, so the generated
migration fails. Add
`postgresql_using="to_json(<column>)"` to the call before you run
`protean db upgrade`.

A converted row keeps the text items the array held, so `['1', '2']` stays a
list of strings. Rows saved after the conversion keep their item types.

PostgreSQL rebuilds each index on the column during `ALTER COLUMN TYPE`, and
`json` has no B-tree operator class. Drop each index on the column, including
the one that `unique=True` created in 0.18, before you convert it.

When a filter uses `any`, `overlap` or `contains` on the field, or the field
needs an `Index`, declare the item type the list holds, such as `list[str]`. The
field then keeps its `ARRAY` column on PostgreSQL, and needs no conversion.

On SQLite, MySQL and MariaDB, set the column of each list field that has a
default to SQL `NULL` in each row that holds the JSON value `null`, so that `isnull=True` finds the row.
