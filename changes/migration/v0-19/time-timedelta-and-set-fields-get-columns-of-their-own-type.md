---
section: true
order: 210
checklist: migrate-data
---
## Time, timedelta and set fields get columns of their own type

The SQL adapter used to give a `time`, `timedelta` or `set[T]` field the column
of a `str` field. The Elasticsearch adapter used to map each of them to
`keyword`. Each field now gets a type of its own, except a `time` field on
Elasticsearch, which keeps `keyword`:

| Field | Database | Old type | Type now | Values in rows saved by 0.18 |
|---|---|---|---|---|
| `time` | PostgreSQL | `VARCHAR` | `TIME WITHOUT TIME ZONE` | Yes, as text such as `09:00:00.0005` |
| `time` | MySQL, MariaDB | `TEXT` | `TIME(6)` | Yes, as text such as `09:00:00.000500` |
| `time` | SQL Server | `VARCHAR(max)` | `TIME` | Yes, as text with no fraction of a second, such as `09:00:00` |
| `time` | SQLite | `VARCHAR` | `TIME` | None, every save failed |
| `time` | Elasticsearch | `keyword` | `keyword` | None, every save failed |
| `timedelta` | PostgreSQL | `VARCHAR` | `INTERVAL` | Yes, as text such as `-1 days +23:00:00` |
| `timedelta` | MySQL, MariaDB | `TEXT` | `DATETIME(6)`, holding the offset from 1970-01-01 | Yes, as text such as `-01:00:00` |
| `timedelta` | SQL Server | `VARCHAR(max)` | `DATETIME2`, holding the offset from 1970-01-01 | None, every save failed |
| `timedelta` | SQLite | `VARCHAR` | `DATETIME`, holding the offset from 1970-01-01 | None, every save failed |
| `timedelta` | Elasticsearch | `keyword` | `long`, holding the number of microseconds | None, every save failed |
| `set[T]` | MySQL, MariaDB | `TEXT` | `JSON`, which is `LONGTEXT` on MariaDB | Yes, for a set of one item, as text such as `urgent`. An empty set and a set of two or more items failed to save |
| `set[T]` | SQL Server | `VARCHAR(max)` | `NVARCHAR(max)`, holding JSON | None, every save failed |
| `set[T]` | SQLite | `VARCHAR` | `JSON` | None, every save failed |
| `set[T]` | Elasticsearch | `keyword` | `text` with a `wildcard` sub-field named `keyword` for `str`, `uuid.UUID`, `str`-valued Enum or `str` choice items, and dynamic for other items | None, every save failed |

For a set, a `list[time]` or a `list[timedelta]` on PostgreSQL, see
[Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).

### Who is affected

New tables and new indexes need nothing. An existing table keeps its old
columns, and an existing index keeps its old mapping. Convert each column that
this list names before the upgraded application saves to it.

- **A `time` or `timedelta` column on PostgreSQL, MySQL or MariaDB**: Convert
  the column and its values.
- **A set column on MySQL or MariaDB**: Convert the column and its one-item
  sets.
- **A `time` column on SQL Server**: Change the column's type. SQL Server
  converts the stored text.
- **A `timedelta` or set column on SQL Server**: Change the column's type. The
  column holds only `NULL`.
- **SQLite**: Convert nothing. The old columns hold the new values. Under
  schema migrations, follow the SQLite step in
  [Schema migrations](#migrate-time-timedelta-and-set-columns).
- **An Elasticsearch index with a `timedelta` or set field**: Recreate the index
  and reindex the data. An index whose only such field is a `time` needs
  nothing.

Until you convert the column:

- **`time` on PostgreSQL**: A filter fails with `operator does not exist`. A
  value stored with an offset fails to load in a field that
  [refuses an offset](#time-fields-refuse-a-utc-offset).
- **`timedelta` on PostgreSQL**: A filter fails with `operator does not exist`.
  A value with a negative day count and a time, such as `-1 days +23:00:00`,
  fails to load.
- **`time` on MySQL and MariaDB**: Every load of a stored value fails with
  `AttributeError`. A save succeeds, and the value it saved fails to load.
- **`timedelta` on MySQL and MariaDB**: Every load of a stored value fails with
  `TypeError`. A save succeeds, and the value it saved fails to load.
- **A set on MySQL and MariaDB**: A one-item set that 0.18 saved fails to load,
  unless the text of its item is `null` or a JSON array. Such a set can load as a
  wrong value, with no error: `{'["a"]'}` loads as `{'a'}`, and `{'null'}` loads
  as `None`. A save succeeds and loads. The set `UPDATE` below then corrupts the
  row, with no error.
- **`timedelta` on SQL Server**: A save succeeds, and the value it saved fails
  to load with `TypeError`.
- **`timedelta` on Elasticsearch**: A range filter and a sort compare the
  microseconds as text. They return wrong results and raise no error.

### Convert the columns

In these examples, `slot` has three optional fields: `opens` is a `time`,
`length` is a `timedelta` and `tags` is a `set[str]`. The column of a value
object's field, such as `window_opens`, takes the same statements.

1. Stop every process that writes to the table or index.
2. Follow the part below for your database.
3. Start the application on Protean 0.19.

A `time` column has no UTC offset. On PostgreSQL, the conversion drops the
offset of each stored `time`. To keep the offsets,
[copy them first](#convert-a-postgresql-column-that-holds-time-text). On MySQL,
MariaDB and SQL Server, 0.18 dropped the offset when it saved the value.

#### PostgreSQL {#convert-time-and-timedelta-columns-on-postgresql}

```sql
ALTER TABLE slot ALTER COLUMN opens TYPE time USING opens::time;
ALTER TABLE slot ALTER COLUMN length TYPE interval USING length::interval;
```

#### MySQL and MariaDB

These statements convert the text that PyMySQL saved. mysqlclient saved some
values as other text. For rows saved through mysqlclient, look at the stored
text and write an `UPDATE` that matches it.

Write `NOT NULL` in place of `NULL` in each `MODIFY` for a required field.

Convert a `time` column with one statement:

```sql
ALTER TABLE slot MODIFY opens TIME(6) NULL;
```

A `timedelta` column needs an `UPDATE` before its type changes. The type change
alone reads the text as a date. It turns `12:10:05` into `2012-10-05` and raises
no error.

1970-01-01 plus each duration must fall in the years 1 to 9999. Clear or change
any other duration first, because the statements fail on it.

The text of a negative `timedelta` depends on the PyMySQL version that saved
it. PyMySQL 1.2.1 and newer write minus 30 minutes as `-00:30:00`. PyMySQL 1.2.0
and older write it as `-1:30:00`, where the sign covers only the hours. The
wrong statement gives a wrong duration and raises no error.

When PyMySQL 1.2.1 or newer saved every row, or no duration is negative, run
this statement:

```sql
UPDATE slot SET length = TIMESTAMPADD(MICROSECOND,
  IF(length LIKE '-%', -1, 1) * (
    ABS(CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED)) * 3600000000
    + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000
    + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000),
  '1970-01-01')
WHERE length NOT LIKE '% %';
```

When PyMySQL 1.2.0 or older saved every row, run this statement:

```sql
UPDATE slot SET length = TIMESTAMPADD(MICROSECOND,
  CAST(SUBSTRING_INDEX(length, ':', 1) AS SIGNED) * 3600000000
    + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(length, ':', 2), ':', -1) AS SIGNED) * 60000000
    + CAST(SUBSTRING_INDEX(length, ':', -1) AS DECIMAL(8, 6)) * 1000000,
  '1970-01-01')
WHERE length NOT LIKE '% %';
```

When both older and newer versions saved rows:

1. Run the second statement with `AND length LIKE '-_:%'` added at its end. Only
   the older versions write a negative duration with a one-digit hour.
2. List the values that both forms can hold, such as `-11:30:00`:

    ```sql
    SELECT id, length FROM slot
    WHERE length REGEXP '^-[1-9][0-9]+:' AND length NOT LIKE '%:00:00';
    ```

3. Find in your application's history which version saved each listed row. Run
   the second statement on the rows of the older versions, with their `id`
   values added to the `WHERE`.
4. Run the first statement.

Each `timedelta` `UPDATE` above skips a value that is already converted. Then
change the type of the column:

```sql
ALTER TABLE slot MODIFY length DATETIME(6) NULL;
```

For a set column, 0.18 stored a set of one item as the text of the item. MySQL
refuses to change an indexed column to `JSON`, so drop an index on the column
first. Write each text as a JSON array, then change the type:

```sql
UPDATE slot SET tags = JSON_ARRAY(tags) WHERE tags IS NOT NULL;
ALTER TABLE slot MODIFY tags JSON NULL;
```

Run the `UPDATE` once, and before Protean 0.19 saves a set to the column. It puts
an array that is already there inside another array. It converts a set of `str`,
`Decimal`, `UUID`, `date` or `time` items. For these item types, change the
`UPDATE`:

- **`int`**: Replace `JSON_ARRAY(tags)` with `CONCAT('[', tags, ']')`.
- **`bool`**: Replace `JSON_ARRAY(tags)` with
  `IF(tags = '1', '[true]', '[false]')`.
- **`datetime`**: Replace `JSON_ARRAY(tags)` with
  `JSON_ARRAY(CONCAT(REPLACE(tags, ' ', 'T'), '+00:00'))`. 0.18 stored the item
  with no UTC offset, and the statement reads it as UTC. 0.18 dropped the offset
  of an aware item and kept its local time. If the application saved items with
  an offset other than UTC, write that offset in place of `+00:00`.
- **`bytes`**: Replace `JSON_ARRAY(tags)` with
  `JSON_ARRAY(REPLACE(TO_BASE64(tags), '\n', ''))`.
- **An Enum**: 0.18 stored the member's name, such as `Color.RED`, or its value,
  such as `red`. Run one `UPDATE` for each member and match both forms, as in
  `UPDATE slot SET colors = '["red"]' WHERE colors IN ('Color.RED', 'red')`. For
  a member whose value is the number 1, write `'[1]'`.
- **`float`**: Keep the `UPDATE`. Then save each row again.
- **`timedelta`**: Keep the `UPDATE` for a row that PyMySQL 1.2.1 or newer saved.
  For a row that PyMySQL 1.2.0 or older saved, use this statement. It writes an
  ISO 8601 duration, and `waits` is a `set[timedelta]` field:

    ```sql
    UPDATE slot JOIN (
      SELECT id, CAST(SUBSTRING_INDEX(waits, ':', 1) AS SIGNED) * 3600
        + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(waits, ':', 2), ':', -1) AS SIGNED) * 60
        + CAST(SUBSTRING_INDEX(waits, ':', -1) AS DECIMAL(8, 6)) AS seconds
      FROM slot WHERE waits IS NOT NULL
    ) AS old USING (id)
    SET waits = JSON_ARRAY(CONCAT(IF(seconds < 0, '-', ''),
      'P', ABS(seconds) DIV 86400, 'DT', ABS(seconds) MOD 86400, 'S'));
    ```

    When both saved rows, choose the rows of each statement by their `id`. Then
    save each row again.

- **A value object**: 0.18 stored text such as `Money object ({'amount': 1})`.
  Run one `UPDATE` for each stored text. Write its fields as JSON, twice, as in
  `'[{"amount": 1}, {"amount": 1}]'`. Then save each row again.
- **Text with a character outside ASCII, on MariaDB**: Write the item twice, as
  in `JSON_ARRAY(tags, tags)`. Then save each row again. The step applies to a
  `str` item and to an Enum value.

The step "save each row again" writes the JSON text that 0.19 writes. Until then,
the set loads, and an `exact` or `in` filter does not find it. An item written
twice loads as one item, and makes the stored text differ from the text the save
writes. Run this script on Protean 0.19 after the type change, with the name of
your field in place of `waits`:

```python
# fragment
with domain.domain_context():
    repository = domain.repository_for(Slot)
    for slot in repository.query.filter(waits__isnull=False).limit(None):
        slot.waits = set(slot.waits)
        repository.add(slot)
```

#### SQL Server

```sql
ALTER TABLE slot ALTER COLUMN opens TIME NULL;
ALTER TABLE slot ALTER COLUMN length DATETIME2 NULL;
ALTER TABLE slot ALTER COLUMN tags NVARCHAR(max) NULL;
```

Write `NOT NULL` for a required field. When an index or a constraint uses the
column, drop it first, as in [Convert a column](#convert-a-column).

#### Schema migrations {#migrate-time-timedelta-and-set-columns}

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each `time` and `timedelta` column whose type
changes. Edit the migration before you run `protean db upgrade`:

- **PostgreSQL**: Add `postgresql_using="opens::time"` or
  `postgresql_using="length::interval"` to the call. For a set column, see
  [Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).
- **MySQL and MariaDB**: The migration also has a call for each set column. Run
  each `UPDATE` with `op.execute(...)` before the call. An `ALTER TABLE` commits
  the statements before it, so a migration that fails keeps their changes. Before
  you run a failed migration again, remove each set `UPDATE` that already ran.
- **SQL Server**: The migration has no call for a set column. Run the
  `ALTER TABLE` statement of that column with `op.execute(...)`.
- **SQLite**: The migration also has a call for each set column. Run it before
  Protean 0.19 saves a `time` or a `timedelta`, while the columns hold only
  `NULL`. When 0.19 has saved one, remove the calls for the `time` and
  `timedelta` columns from this migration and from each later one. The calls
  replace `09:30:00` with the number 9, and the row then fails to load.

#### Elasticsearch {#reindex-an-elasticsearch-index}

Elasticsearch cannot change a field's type in place. In these commands, the
index is `slot` and the server is `localhost:9200`.

1. When an earlier attempt stopped before it deleted `slot`, delete the
   `slot-copy` it left. Then create `slot-copy` with `dynamic` set to `false`, so
   that it stores each document and guesses no field types. With guessed types,
   text such as `2026-01-01` makes a field a `date`, and other text then fails to
   copy:

    ```bash
    curl -X PUT "localhost:9200/slot-copy" \
      -H "Content-Type: application/json" \
      -d '{"mappings": {"dynamic": false}}'
    ```

    Copy the index:

    ```bash
    curl -X POST "localhost:9200/_reindex?refresh=true" \
      -H "Content-Type: application/json" \
      -d '{"source": {"index": "slot"}, "dest": {"index": "slot-copy"}}'
    ```

2. Check that `failures` is empty in the response. Check that both indexes give
   the same `count`:

    ```bash
    curl "localhost:9200/slot/_count"
    curl "localhost:9200/slot-copy/_count"
    ```

    Then delete the index:

    ```bash
    curl -X DELETE "localhost:9200/slot"
    ```

3. Create the index with its new mapping:

    ```bash
    protean db setup
    ```

    Check that the index exists and that each `timedelta` field has the type
    `long`. Without the index, the next step creates one with guessed types:

    ```bash
    curl "localhost:9200/slot/_mapping"
    ```

4. Copy the data back:

    ```bash
    curl -X POST "localhost:9200/_reindex?refresh=true" \
      -H "Content-Type: application/json" \
      -d '{"source": {"index": "slot-copy"}, "dest": {"index": "slot"}}'
    ```

5. Check `failures` and compare the two counts again, as in step 2. Then delete
   the copy:

    ```bash
    curl -X DELETE "localhost:9200/slot-copy"
    ```
