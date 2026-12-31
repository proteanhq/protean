---
section: true
order: 130
checklist: migrate-data
---
## A declared identifier gets a column of its own type

The SQL adapter used to type an identifier column from the domain's
`identity_type`. An `Auto(identifier=True, increment=True)` column was the
exception, and was `INTEGER` on every `identity_type`. A
`String(identifier=True)` field on a `uuid` domain got a UUID column, and an
`Integer(identifier=True)` field on a `string` domain got a `VARCHAR(255)`
column. The first saved only UUID-shaped strings. The second stored its values
as text, so rows sorted and compared as text.

A declared identifier now gets a column of its own type on every
`identity_type`:

| Identifier | Column now |
|---|---|
| A `str` with `max_length=n` | `VARCHAR(n)` |
| `auto()` annotated `str` with no `max_length`, on the `uuid` strategy | `VARCHAR(36)` |
| An `int` | `INTEGER` |
| A `uuid.UUID` | UUID |
| An `Auto` field that sets `identity_type` | the column of that `identity_type` |

A UUID column is `CHAR(32)` on SQLite and MySQL, `UUID` on PostgreSQL and
`UNIQUEIDENTIFIER` on SQL Server.

The implicit `id` field, and an `auto()` field annotated with the type of the
domain's `identity_type`, keep the column type the `identity_type` sets. On a
`string` domain, the length of that column depends on the field:

| Identifier on a `string` domain | Column now |
|---|---|
| `auto()` with `max_length=n` | `VARCHAR(n)` |
| The implicit `id`, on the `uuid` strategy | `VARCHAR(36)` |
| `auto()` with no `max_length`, on the `uuid` strategy | `VARCHAR(36)` |

On the `function` strategy, a `string` domain requires a `max_length` on an
`auto()` identifier and raises `ConfigurationError` for the implicit `id`. See
[A key `str` field needs a `max_length`](#a-key-str-field-needs-a-max_length).

A column that links to an entity, such as a child's `<parent>_id` column, takes
the type of the identifier it points to. Outside MySQL and MariaDB, a string link
column carries no length.

On an `integer` domain, `Domain.init()` used to refuse an `Auto` field that sets
`identity_type="string"` or `"uuid"`. With `"uuid"`, that field now gets a UUID
column. With `"string"`, it gets the `VARCHAR` length that the table above gives
an `auto()` identifier on a `string` domain.

### Who is affected

New tables need nothing. An existing table needs a conversion when its
identifier column or a link column changes type. The domain's `identity_type`
gave the old column: `VARCHAR(255)` on `string`, `INTEGER` on `integer` and
UUID on `uuid`. Compare it with the column the table above gives. For an
identifier that had `increment=True`, follow
[`Auto(increment=True)` is removed](#autoincrementtrue-is-removed).

- **An `int` identifier on a `string` domain**: PostgreSQL refuses to
  compare a `VARCHAR` column with an integer, so a lookup fails until you
  convert the column. MySQL, MariaDB and SQLite convert the value in a
  lookup. Until you convert the column, they still sort and compare its
  values as text.
- **A `str` identifier on a `uuid` domain**: The column held only
  UUID-shaped strings. Convert the column and rewrite its values in the form
  Protean returned on load: lowercase hex digits in groups of 8, 4, 4, 4 and
  12, joined with `-`.
- **A `str` identifier on an `integer` domain**: The column held only
  numeric strings. Convert it to `VARCHAR(n)`, where `n` is the field's
  `max_length`.
- **An `int` identifier on a `uuid` domain**: Saves failed before, so the
  table holds no rows. Drop it and let Protean create it again.
- **Any other identifier whose column changes type**: Convert the column to
  the type in the table above, the same way as `invoice` below.
- **A link to a converted identifier**: Convert the link column to the same
  base type as the identifier.

An `INTEGER` column holds values up to 2147483647. When the stored values of
an `int` identifier exceed it, the conversion fails. Declare that column
as `BIGINT` in a custom database model, and convert the column to `BIGINT`.

An identifier declared as `number: Decimal = field(identifier=True)`
[raises `IncorrectUsageError`](#an-identifier-declared-with-field-follows-the-identifier-rules)
on every database. Annotate it `str`, and convert its column and each link column
to `VARCHAR`, the same way as `book` below.

### Convert the columns

In these examples, `book` has a `str` identifier `isbn` on a `uuid` domain,
and `invoice` has an `int` identifier `number` on a `string` domain.

PostgreSQL:

```sql
ALTER TABLE invoice ALTER COLUMN number TYPE INTEGER USING number::integer;
ALTER TABLE book ALTER COLUMN isbn TYPE VARCHAR(255) USING isbn::text;
```

MySQL and MariaDB:

```sql
ALTER TABLE invoice MODIFY number INTEGER NOT NULL;
ALTER TABLE book MODIFY isbn VARCHAR(255) NOT NULL;
UPDATE book SET isbn = LOWER(CONCAT_WS('-',
    SUBSTR(isbn, 1, 8), SUBSTR(isbn, 9, 4), SUBSTR(isbn, 13, 4),
    SUBSTR(isbn, 17, 4), SUBSTR(isbn, 21, 12)));
```

A link column is nullable. In a MySQL `MODIFY` or a SQL Server `ALTER COLUMN`
for a link column, write `NULL` in place of `NOT NULL`. A PostgreSQL
`ALTER COLUMN ... TYPE` takes no nullability clause.

SQL Server refuses to alter a column that a primary key or `UNIQUE`
constraint uses. For each table, find the constraint names in
`sys.key_constraints`, drop the constraints, and add them back after the
`ALTER`:

```sql
ALTER TABLE invoice DROP CONSTRAINT <primary_key_name>;
ALTER TABLE invoice DROP CONSTRAINT <unique_name>;
ALTER TABLE invoice ALTER COLUMN number INTEGER NOT NULL;
ALTER TABLE invoice ADD PRIMARY KEY (number);
ALTER TABLE invoice ADD UNIQUE (number);

ALTER TABLE book DROP CONSTRAINT <primary_key_name>;
ALTER TABLE book DROP CONSTRAINT <unique_name>;
ALTER TABLE book ALTER COLUMN isbn VARCHAR(255) NOT NULL;
UPDATE book SET isbn = LOWER(isbn);
ALTER TABLE book ADD PRIMARY KEY (isbn);
ALTER TABLE book ADD UNIQUE (isbn);
```

SQL Server converts a `UNIQUEIDENTIFIER` to uppercase text, so the `UPDATE`
lowercases it.

SQLite cannot change a column's type. For the `str` identifier, rewrite the
values:

```sql
UPDATE book SET isbn = lower(
    substr(isbn, 1, 8) || '-' || substr(isbn, 9, 4) || '-' ||
    substr(isbn, 13, 4) || '-' || substr(isbn, 17, 4) || '-' ||
    substr(isbn, 21, 12));
```

For the `int` identifier, rebuild `invoice`, so its values sort as
numbers:

1. Rename the old table:

    ```sql
    ALTER TABLE invoice RENAME TO invoice_old;
    ```

2. Run `domain.setup_database()`, so Protean creates `invoice`.
3. Copy the rows, and drop the old table:

    ```sql
    INSERT INTO invoice (number, customer, _version)
        SELECT CAST(number AS INTEGER), customer, _version FROM invoice_old;
    DROP TABLE invoice_old;
    ```
