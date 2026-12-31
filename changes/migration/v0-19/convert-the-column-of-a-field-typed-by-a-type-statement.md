---
section: true
order: 230
checklist: migrate-data
---
## Convert the column of a field typed by a `type` statement

In 0.18, the SQL adapter gave an unlimited text column to a field whose type is a
`type` statement, such as `starts_at: Moment | None` with
`type Moment = datetime`. The field now gets the column of the statement's value.
The change covers a field that an element class declares, with the `type`
statement before or after the class, and the fields of an embedded value object.
A plain mixin's field with a `type` statement and no `field()`
[raises an error](#a-field-typed-by-a-type-statement-gets-a-typed-column).

### Who is affected

New tables and new indexes need nothing. An existing table keeps its text column,
and an existing Elasticsearch index keeps the `keyword` mapping of the field.
A `type` statement whose value is `str` or an Enum with `str` values needs
nothing. For each other value, convert the column with the steps that this table
names:

| Value of the `type` statement | Steps |
|---|---|
| `datetime`, `date`, `int`, `float`, `bool`, `Decimal`, `list[T]`, `dict[str, T]` | [Convert the columns](#convert-the-columns-of-shared-types) |
| A value object | [A value object](#convert-a-value-object-shared-type) |
| `time`, `timedelta`, `set[T]` | [Time, timedelta and set fields](#time-timedelta-and-set-fields-get-columns-of-their-own-type) |
| `uuid.UUID`, an Enum with `int` values | [Enum and UUID fields](#enum-and-uuid-fields-store-their-values-in-typed-columns) |
| `bytes` | [`bytes` fields](#bytes-fields-get-a-binary-column) |

For an Elasticsearch index, change the mapping with the steps in
[Elasticsearch](#reindex-an-elasticsearch-index).

Until you convert the column:

- **PostgreSQL**: A `float` and a `Decimal` fail to load. So does a `datetime`
  whose text has an offset with no minutes, such as `+00`. A `list[str]` loads the
  single characters of its text and raises no error.
- **SQLite**: A `False` loads as `True`. A filter compares the text of a
  `datetime`, so it can miss a value that 0.18 saved, or return a wrong row.
  A range filter on an `int` or a `float` compares text, as it did in 0.18.

### Convert the columns { #convert-the-columns-of-shared-types }

In these examples, `shipment` has these optional fields, each typed by a `type`
statement: `starts_at` is a `datetime`, `due_on` is a `date`, `quantity` is an
`int`, `weight` is a `float` and `express` is a `bool`. The column of a value
object's field, such as `window_starts_at`, takes the same statements.

1. Stop every process that writes to the table.
2. Follow the part below for your database.
3. Start the application on Protean 0.19.

#### PostgreSQL { #convert-shared-types-on-postgresql }

Run the statements in one database session. The time zone setting makes
PostgreSQL read a `datetime` that has no offset as UTC:

```sql
SET TIME ZONE 'UTC';
ALTER TABLE shipment ALTER COLUMN starts_at TYPE timestamp
    USING starts_at::timestamptz AT TIME ZONE 'UTC';
RESET TIME ZONE;
ALTER TABLE shipment ALTER COLUMN due_on TYPE date USING due_on::date;
ALTER TABLE shipment ALTER COLUMN quantity TYPE integer USING quantity::integer;
ALTER TABLE shipment ALTER COLUMN weight TYPE double precision
    USING weight::double precision;
ALTER TABLE shipment ALTER COLUMN express TYPE boolean USING express::boolean;
```

For a `Decimal`, a `list[str]` or a `dict`, use the `quantity` statement with
`numeric`, `varchar[]` or `json` in place of `integer`. For a `Decimal` with a
`precision` and a `scale`, write them, as in `numeric(19, 4)`. For a list of
another item type, convert the column to `varchar[]` first. Then see
[Convert a list or set column on PostgreSQL](#convert-a-list-or-set-column-on-postgresql).

#### MySQL and MariaDB { #convert-shared-types-on-mysql }

```sql
ALTER TABLE shipment MODIFY starts_at DATETIME(6) NULL;
ALTER TABLE shipment MODIFY due_on DATE NULL;
ALTER TABLE shipment MODIFY quantity INTEGER NULL;
ALTER TABLE shipment MODIFY weight FLOAT NULL;
ALTER TABLE shipment MODIFY express BOOL NULL;
```

Write `NOT NULL` in place of `NULL` for a required field. For a `Decimal`, write
`NUMERIC` with the field's `precision` and `scale`, as in `NUMERIC(19, 4)`. For a
`list` or a `dict`, write `JSON`. 0.18 failed to save a value of either type, so
the column holds only `NULL`.

0.18 dropped the offset of a `datetime` and kept its local time. 0.19 reads the
value as UTC. When the application saved another offset, change those values to
UTC first.

#### SQL Server { #convert-shared-types-on-sql-server }

```sql
ALTER TABLE shipment ALTER COLUMN starts_at DATETIME2 NULL;
ALTER TABLE shipment ALTER COLUMN due_on DATE NULL;
ALTER TABLE shipment ALTER COLUMN quantity INTEGER NULL;
ALTER TABLE shipment ALTER COLUMN weight FLOAT NULL;
ALTER TABLE shipment ALTER COLUMN express BIT NULL;
```

The notes for MySQL on `NOT NULL`, `Decimal` and offsets apply here too. For a
`list` or a `dict`, write `NVARCHAR(max)`. 0.18 saved an empty string in place of
each `list`, so its items are lost. Set each such row to `NULL`, or to `[]` for a
required field.

#### SQLite { #convert-shared-types-on-sqlite }

In such a column, 0.18 saved a `datetime`, `date`, `int`, `float`, `bool` or
`bytes` value. It failed to save a `Decimal`, `list`, `dict`, `time`, `timedelta`
or `uuid.UUID` value, so those columns hold only `NULL`. SQLite cannot change a
column's type, so rebuild the table. For a database under schema
migrations, follow [Schema migrations](#migrate-shared-type-columns) in place of
these steps.

1. Copy the database file.
2. Drop each index that an `Index` declares on the table. Then rename the table:

    ```sql
    ALTER TABLE shipment RENAME TO shipment_old;
    ```

3. Run `domain.setup_database()`, so Protean creates `shipment` and its indexes.
4. Copy the rows. A `datetime` becomes UTC text with no offset, which is the text
   that 0.19 saves:

    ```sql
    INSERT INTO shipment
        (id, starts_at, due_on, quantity, weight, express, _version)
    SELECT id,
        strftime('%Y-%m-%d %H:%M:%S', substr(starts_at, 1, 19) || CASE
            WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 27)
            ELSE substr(starts_at, 20) END)
        || CASE
            WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 20, 7)
            ELSE '.000000' END,
        due_on, quantity, weight, express, _version
    FROM shipment_old;
    ```

5. List each `datetime` that SQLite could not read, such as one whose offset has
   seconds. Write its UTC value to `shipment` by hand:

    ```sql
    SELECT old.id, old.starts_at FROM shipment_old AS old
    JOIN shipment AS new ON new.id = old.id
    WHERE old.starts_at IS NOT NULL AND new.starts_at IS NULL;
    ```

    For a required field, the `INSERT` in step 4 fails on such a value. Correct
    the value in `shipment_old` first.

6. Drop the old table:

    ```sql
    DROP TABLE shipment_old;
    ```

#### Schema migrations { #migrate-shared-type-columns }

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for each column whose type changes. Edit the migration
before you run `protean db upgrade`:

- **PostgreSQL**: Add the cast to each call, such as
  `postgresql_using="quantity::integer"`. For a `datetime`, add
  `postgresql_using="starts_at::timestamptz AT TIME ZONE 'UTC'"`. Run
  `SET TIME ZONE 'UTC'` with `op.execute(...)` before the call, and
  `RESET TIME ZONE` after it.
- **MySQL, MariaDB and SQL Server**: The call needs no change.
- **SQLite**: The generated call turns a `datetime` or a `date` into its year, so
  `2026-01-01 09:00:00+00:00` becomes `2026`. Keep the text in a second column.
  Add these lines at the start of `upgrade()`. The first statement stops the
  migration before it changes the table when SQLite cannot read a `datetime`,
  such as one whose offset has seconds:

    ```python
    # fragment
    unread = op.get_bind().exec_driver_sql(
        """
        SELECT id, starts_at FROM shipment
        WHERE starts_at IS NOT NULL
        AND datetime(substr(starts_at, 1, 19) || CASE
            WHEN substr(starts_at, 20, 1) = '.' THEN substr(starts_at, 27)
            ELSE substr(starts_at, 20) END) IS NULL
        """
    ).all()
    if unread:
        raise ValueError(f"SQLite cannot read these datetimes: {unread}")
    op.execute("ALTER TABLE shipment ADD COLUMN starts_at_text VARCHAR")
    op.execute("ALTER TABLE shipment ADD COLUMN due_on_text VARCHAR")
    op.execute("UPDATE shipment SET starts_at_text = starts_at, due_on_text = due_on")
    ```

    Add these lines at the end of `upgrade()`:

    ```python
    # fragment
    op.execute(
        """
        UPDATE shipment SET due_on = due_on_text, starts_at =
            strftime('%Y-%m-%d %H:%M:%S', substr(starts_at_text, 1, 19) || CASE
                WHEN substr(starts_at_text, 20, 1) = '.'
                THEN substr(starts_at_text, 27)
                ELSE substr(starts_at_text, 20) END)
            || CASE
                WHEN substr(starts_at_text, 20, 1) = '.'
                THEN substr(starts_at_text, 20, 7)
                ELSE '.000000' END
        """
    )
    op.execute("ALTER TABLE shipment DROP COLUMN starts_at_text")
    op.execute("ALTER TABLE shipment DROP COLUMN due_on_text")
    ```

    When the migration raises `ValueError`, replace each listed value with its UTC
    value, such as `2026-01-01 03:06:32+00:00` for `2026-01-01 09:00:00+05:53:28`.
    Then run `protean db upgrade` again.

#### A value object { #convert-a-value-object-shared-type }

In 0.18, a field such as `dropoff: Place | None`, with `type Place = Address`,
had one text column named `dropoff`. It now has one column for each field of the
value object, such as `dropoff_city`. PostgreSQL, SQL Server and SQLite failed to
save a value to the old column. MySQL and MariaDB stored text such as
`Address object ({'city': 'Pune'})`.

1. Add a column for each field of the value object, with the type that a new
   table has.
2. On MySQL and MariaDB, copy each part of the stored text to its column.
3. Drop the old column.
