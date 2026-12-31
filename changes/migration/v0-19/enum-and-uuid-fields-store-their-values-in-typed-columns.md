---
section: true
order: 200
checklist: migrate-data
---
## Enum and UUID fields store their values in typed columns

An Enum field holds the Enum member, and a `uuid.UUID` field holds a `UUID`
object. Protean stores the member's value and the UUID, and loads them back as
the member and a `UUID` object.

The SQL adapter used to give an Enum field and a `uuid.UUID` field that is not
an identifier the column of a `str` field. On PostgreSQL, it gave a
`VARCHAR[]` column to every `list[X | None]`, `list[time]` and
`list[timedelta]` field and to every list field whose item type has `choices`.
It gave every set field a `VARCHAR` column. Each now gets a column of the type
it stores:

| Field | Column now |
|---|---|
| An Enum whose values are all `str` | the column of a `str` field, unchanged |
| An Enum whose values are all `int` | `INTEGER` |
| A `uuid.UUID` field | UUID |
| `list[E]` on PostgreSQL, with an Enum `E` whose values are all `int` | `INTEGER[]` |
| `list[time]` on PostgreSQL | `TIME WITHOUT TIME ZONE[]` |
| `list[timedelta]` on PostgreSQL | `INTERVAL[]` |
| <code>list[X &#124; None]</code>, `set[X]` or <code>set[X &#124; None]</code> on PostgreSQL | the column of `list[X]`, such as `INTEGER[]` for <code>list[int &#124; None]</code> |
| A list or set on PostgreSQL whose item type has `choices` that share one value type | the column of a list with the same item type and no `choices`, such as `INTEGER[]` for `int` choices |

An item type gets `choices` from a
[shared field type](../../reference/fields/defining-fields.md#shared-field-types), as in
`list[Size]` with `type Size = Annotated[int, field(choices=[2, 10])]`, or from the
`content_type` of a `List`, as in `List(content_type=Integer(choices=[2, 10]))`.

A UUID column is `CHAR(32)` on SQLite, MySQL and MariaDB, `UUID` on PostgreSQL
and `UNIQUEIDENTIFIER` on SQL Server. A `list[uuid.UUID]` field keeps its
`VARCHAR[]` column on PostgreSQL.

The Elasticsearch adapter maps an Enum field with `int` values to `integer`.
It used to map the field to `keyword`.

A text lookup (`iexact`, `contains`, `icontains`, `startswith` or `endswith`)
on a `uuid.UUID` field that is not an identifier now raises
`NotImplementedError` on every adapter. Filter the field with `exact` or `in`.

### Who is affected

New tables and new indexes need nothing. An existing table keeps its old
columns, and an existing index keeps its old mapping.

- **A `uuid.UUID` field that is not an identifier**: Convert its column to
  the UUID column type.
- **An Enum field with `int` values**: Convert its column to `INTEGER`.
- **A `list[E]` field with an `int`-valued Enum `E`, on PostgreSQL**: Convert
  its column to `INTEGER[]`.
- **A `list[time]` or `list[timedelta]` field on PostgreSQL**: Convert its
  column to `TIME[]` or `INTERVAL[]`.
- **A `list[X | None]` field on PostgreSQL**: Convert its column to the column
  of `list[X]`. When `X` is `str`, `bytes`, `uuid.UUID` or an Enum with `str`
  values, the column stays `VARCHAR[]` and needs no conversion.
- **A `set[X]` or `set[X | None]` field on PostgreSQL**: Convert its column to
  the column of `list[X]`.
- **A list field on PostgreSQL whose item type has `choices`**: Convert its
  column to the column of a list with the same item type and no `choices`. When
  the choices are `str`, `bytes`, `uuid.UUID` or members of an Enum with `str`
  values, the column stays `VARCHAR[]` and needs no conversion.
- **An Elasticsearch index with an Enum field that has `int` values**: Drop
  and recreate the index, then reindex the data.
- **A filter with a text lookup on a `uuid.UUID` field**: Replace the lookup
  with `exact` or `in`.

### Convert the columns

In these examples, `shipment` has a `uuid.UUID` field `tracking_ref` and an
Enum field `priority` whose values are `int`.

PostgreSQL:

```sql
ALTER TABLE shipment ALTER COLUMN tracking_ref TYPE uuid USING tracking_ref::uuid;
ALTER TABLE shipment ALTER COLUMN priority TYPE INTEGER USING priority::integer;
```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each changed column. On PostgreSQL, add
`postgresql_using="tracking_ref::uuid"` or
`postgresql_using="priority::integer"` to the call before you run
`protean db upgrade`.

The UUID column on SQLite, MySQL and MariaDB holds 32 lowercase hex digits
with no `-`. Rewrite each stored UUID in that form when you convert the
column.

### Convert a list or set column on PostgreSQL

In these examples, `shift` has these fields on PostgreSQL: `headcounts` is a
`list[int | None]`, `breaks` is a `list[timedelta | None]`, `checkins` is a
`list[datetime | None]` and `badges` is a `set[int | None] | None`. A
`list[time]` field takes the statement for `time` items, and a `list[timedelta]`
field takes the statement for `timedelta` items. An item type with `choices`
takes the statements of the same item type without `choices`.

1. Stop every process that writes to the table.
2. Convert the column with the statement for its item type.
3. Start the application on Protean 0.19.

An `int` item converts with a cast:

```sql
ALTER TABLE shift ALTER COLUMN headcounts TYPE integer[] USING headcounts::integer[];
```

An Enum item with `int` values takes the same cast. For the other item types,
replace `integer[]` with the new column type:

| Item type | Column type |
|---|---|
| `float` | `float[]` |
| `bool` | `boolean[]` |
| `date` | `date[]` |
| `time` | `time[]` |
| `Decimal` | `numeric[]` |
| A value object | `json[]` |

An `INTEGER[]` column holds items up to 2147483647. The cast fails on a larger
stored item, and so does a later save. For larger items, declare the column as
`ARRAY(BigInteger)` in a
[custom database model](../change-state/database-models.md), and
replace `integer[]` with `bigint[]` in the statement.

The `time[]` column has no UTC offset. The conversion drops the offset of each
stored `time` item. A `list[time | None]` field that an element class declares
[refuses an item with an offset](#time-fields-refuse-a-utc-offset).

The column can hold a `timedelta` item in two text forms. Protean 0.18 stored
PostgreSQL interval text, such as `-1 days +23:00:00` for minus one hour. A
build of 0.19 from before its release could store ISO 8601 text, such as
`-PT1H`. PostgreSQL refuses to cast a negative duration in the ISO 8601 form to
`interval`. This temporary function converts both forms. Run both statements in
one database session:

```sql
CREATE FUNCTION pg_temp.durations(varchar[]) RETURNS interval[]
LANGUAGE sql STRICT AS $$
  SELECT coalesce(array_agg(
    CASE WHEN x LIKE '-P%' THEN -(substr(x, 2)::interval) ELSE x::interval END
    ORDER BY o), '{}')
  FROM unnest($1) WITH ORDINALITY u(x, o)
$$;
ALTER TABLE shift ALTER COLUMN breaks TYPE interval[] USING pg_temp.durations(breaks);
```

A `datetime` item was stored with its own UTC offset, and a direct cast to
`timestamp[]` drops the offset. This form converts each item to UTC and reads
an item with no offset as UTC. Run the statements in one database session:

```sql
SET TIME ZONE 'UTC';
ALTER TABLE shift ALTER COLUMN checkins TYPE timestamp[]
    USING checkins::timestamptz[]::timestamp[];
RESET TIME ZONE;
```

Protean 0.18 gave a set field a `VARCHAR` column. Convert that column to
`VARCHAR[]` first:

```sql
ALTER TABLE shift ALTER COLUMN badges TYPE varchar[] USING badges::varchar[];
```

A set of `str`, `bytes`, `uuid.UUID` or `str`-valued Enum items needs no other
statement. For any other item type, convert the `VARCHAR[]` column with the
statement for a list of that item type.

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each of these columns, except a set of `str`,
`bytes`, `uuid.UUID` or `str`-valued Enum items. Add the cast to the call, such
as `postgresql_using="headcounts::integer[]"`. Run the `CREATE FUNCTION` or
`SET TIME ZONE` statement with `op.execute(...)` before the call, and the
`RESET TIME ZONE` statement after it. For a set column, cast twice, as in
`postgresql_using="badges::varchar[]::integer[]"`.

Alembic does not detect the change from `VARCHAR` to `VARCHAR[]`, so
`protean db check` does not report those set columns either. Run the
`ALTER TABLE` statement to `varchar[]` with `op.execute(...)` in a
[migration you write by hand](../compose-a-domain/schema-migrations.md#know-what-autogenerate-cannot-do).

Until you convert a `VARCHAR[]` column whose type changes:

- **`float` and `Decimal` items**: Every load and save of the field fails with
  `Unknown PG numeric type: 1015`, including an empty list and `NULL`.
- **Enum items with `int` values**: The item fails to load. An item of an Enum
  that is also a subclass of `int`, such as an `IntEnum`, loads.
- **Value object items**: The item fails to load.
- **`timedelta` items**: The item fails to load when its interval text has a
  negative day count and a time, such as `-1 days +23:00:00`.
- **`time` items**: An item stored with a UTC offset, such as `09:30:00+00` or
  `09:30:00+05:30`, fails to load in a field that
  [refuses an offset](#time-fields-refuse-a-utc-offset). A `time` field without
  that rule loads `09:30:00+05:30` with its offset. It refuses an offset with no
  minutes, such as `09:30:00+00`.
- **`datetime` items**: A new item is stored as UTC text with no offset, and
  loads UTC-aware. An item whose `choices` come from a `Literal` follows the
  `Literal` rule above.
- **Filters**: `exact`, `contains`, `overlap` and `any` fail with
  `operator does not exist`, for every item type.

Until you convert the `VARCHAR` column of a set field, a set that Protean 0.19
saves does not load back equal. A `set[str]` field loads the single characters
of the stored text and raises no error. A set of `float` or `Decimal` items
fails to load and save with `Unknown PG numeric type: 1043`.
