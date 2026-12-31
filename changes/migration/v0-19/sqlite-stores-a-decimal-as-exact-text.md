---
section: true
order: 180
checklist: migrate-data
---
## SQLite stores a `Decimal` as exact text

SQLite stored a `Decimal` in a `NUMERIC` column, which holds a fraction as a
float. A float keeps about 15 digits, so a saved `123456789012345.1234` loaded
with other last digits. A new table now stores the exact value as text, and the
column sorts and compares by number. A
[custom model](../../reference/adapters/database/sqlite.md#sqlalchemy-model) that declares the
column's type keeps that type. See
[Decimals on SQLite](../../reference/adapters/database/sqlite.md#decimals).

### Who is affected

- **Existing tables with a `Decimal` field**: The column stays `NUMERIC` until you
  convert it. Loads and filters still work. A value with more digits than a float
  holds is still rounded, and an `exact` or `in` filter can miss it. SQLite no
  longer uses a [partial index](../../reference/domain-elements/indexes.md) whose condition
  compares a `Decimal`, so a filter that used the index reads the whole table.
- **Code that prints a loaded value**: A field with `scale=4` loaded a saved
  `10.50` as `Decimal("10.5000")`. It now loads `Decimal("10.50")` from a new
  table and `Decimal("10.5")` from a `NUMERIC` column. The three are equal.
  Format the value with a fixed number of places, such as
  `f"{invoice.total:.2f}"`.
- **Code that filters by `iexact`, `contains`, `icontains`, `startswith` or
  `endswith`**: These lookups search the stored text. A `NUMERIC` column holds a
  saved `10.50` as `10.5`, and a text column holds `10.50`. When you save `10.50`
  to a text column, `total__iexact="10.5"` and `total__endswith=".5"` do not find
  the row. A converted row holds `10.5`, and both find it. To find a number, use
  `total=Decimal("10.5")`.
- **Raw SQL that reads a `Decimal` column**: On a text column, a query returns
  text such as `"10.50"`. `total < 100` compares numbers. A function result such
  as `coalesce(total, 0)` is text, and SQLite sorts text after every number, so
  `coalesce(total, 0) < 100` finds no row that has a total. Name the collation to
  compare the result as a number:
  `coalesce(total, '0') COLLATE protean_decimal < '100'`.
- **Tools outside Protean that open the database**: They can read the column.
  Sorting by it or comparing it with a value raises an error, and so do
  [some writes](../../reference/adapters/database/sqlite.md#other-tools).
- **Aggregates with many rows that sort by a `Decimal`**: A sort without an index
  takes longer. Declare an [`Index`](../../reference/domain-elements/indexes.md) on the field.

### Convert the column

When the database is not under schema migrations,
[adopt them](../compose-a-domain/schema-migrations.md#adopt-migrations-on-an-existing-database)
first. Leave each `Decimal` column as it is, because these steps convert it.

1. Stop every process that uses the database, and copy the database file.
2. Write the migration. It changes each `Decimal` column to text with the
   collation `protean_decimal`. A column whose type a custom model declares gets
   the declared type:

    ```shell
    protean db migrate -m "store exact decimals" --domain=my_domain
    ```

3. Apply it:

    ```shell
    protean db upgrade --domain=my_domain
    ```

4. Start the application on Protean 0.19.

The conversion writes the value that Protean loads from the `NUMERIC` column. It
cannot restore digits that the float lost: a saved `123456789012345.125` becomes
`123456789012345.12`. To correct such a value, save it again from its original
source.

The migration also rebuilds each partial index that an `Index` declares when its
condition compares a converted `Decimal`, because the condition must now compare
text. When you wrote the index in raw SQL with `Index.from_sql`, do two things
before you write the migration:

- Quote the number: `WHERE total > '5.5'`. SQLite does not use the index for a
  Protean filter when the number is unquoted.
- [Give the index a `name=`](../compose-a-domain/schema-migrations.md#write-a-changed-raw-index-by-hand).
  The migration does not rebuild an unnamed raw index, so its condition still
  compares a number.
