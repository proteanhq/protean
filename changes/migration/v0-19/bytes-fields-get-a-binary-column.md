---
section: true
order: 220
checklist: migrate-data
---
## `bytes` fields get a binary column

The SQL adapter used to give a `bytes` field the column of a `str` field. It now
gives the field the binary column of the database:

| Database | Column before | Column now |
|---|---|---|
| PostgreSQL | `VARCHAR` | `BYTEA` |
| SQLite | `VARCHAR` | `BLOB` |
| MySQL and MariaDB | `TEXT` | `LONGBLOB` |
| SQL Server | `VARCHAR(max)` | `VARBINARY(max)` |

An identifier declared as `digest: bytes = field(identifier=True)`
[raises `IncorrectUsageError`](#an-identifier-declared-with-field-follows-the-identifier-rules)
on every database when Python creates the class.

The change covers a `bytes | None` field, a `bytes` field with `choices` and a
`bytes` field of an embedded value object. A list, set or dict of `bytes` gets no binary column. Protean 0.19
stores its values as base64 text.

MySQL, MariaDB and SQL Server cannot use the new column as a key. On these
databases Protean raises `IncorrectUsageError` when it builds the model for an
aggregate, entity or projection with a unique `bytes` field or an `Index` over a
`bytes` field. The error names the field and the class. Protean accepts both when a
[custom database model](../change-state/database-models.md)
declares a sized column for the field, such as `VARBINARY(64)`. PostgreSQL and
SQLite accept both.

### Who is affected

- **A table with a `bytes` field on PostgreSQL, MySQL, MariaDB or SQL Server**:
  Convert the column before you deploy.
- **A table with a `bytes` field on SQLite**: No statement is needed. The old
  column already holds the bytes, and the field loads and filters as before.
  `protean db check` reports the column as changed.
- **A `bytes` identifier on any database**: Use a `str` identifier with a
  `max_length`, or a generated identifier.

A unique `bytes` field and an `Index` over a `bytes` field failed on MySQL,
MariaDB and SQL Server in Protean 0.18 too.

### Convert the columns { #convert-the-bytes-columns }

In these examples, `attachment` has a required `bytes` field `content`. Stop
every process that writes to the table before you convert it.

#### PostgreSQL

The old column holds each value as hex text, such as `\x00ff`. Protean 0.18
loaded that text as the value. When the application then saved the aggregate, the
column got the hex text of the hex text, such as `\x5c7830306666`. Restore those
rows first. Run this statement again until it reports `UPDATE 0`:

```sql
UPDATE attachment
SET content = convert_from(content::bytea, 'UTF8')
WHERE content ~ '^\\x5c78((3[0-9]|6[1-6]){2})*$';
```

The statement also changes a value that your application saved as `\x` followed
by an even number of lowercase hex digits, such as the bytes `b"\\x00ff"`. When
your application saves such values, compare the rows with their source first.

Then convert the column:

```sql
ALTER TABLE attachment ALTER COLUMN content TYPE bytea USING content::bytea;
```

On a database under schema migrations, `protean db migrate` generates an
`alter_column(...)` call for the column. Run the `UPDATE` statement first. Then
add `postgresql_using="content::bytea"` to the call, and run
`protean db upgrade`.

#### MySQL and MariaDB

Both databases refuse bytes that are not valid UTF-8 in a `TEXT` column, so the
old column holds only UTF-8 values. This statement keeps them. Write `NULL` in
place of `NOT NULL` for an optional field:

```sql
ALTER TABLE attachment MODIFY content LONGBLOB NOT NULL;
```

#### SQL Server

Protean 0.18 stored the bytes of a new aggregate unchanged. It loaded each byte
above `0x7F` as other bytes, so a later save of the aggregate stored changed
bytes: `b"\x00\xff"` became `b"\x00\xc3\xbf"`. No statement can tell a changed
value from an unchanged one. A row whose `_version` is 0 was never saved again.
For every other row with a byte above `0x7F`, compare the value with its source
or a backup, and correct it.

SQL Server refuses to alter the column to `VARBINARY(max)` directly. Copy the
values through a new column, and run each statement as its own batch. Leave out
the third statement for an optional field. When an index or a constraint covers
the column, drop it before `DROP COLUMN`:

```sql
ALTER TABLE attachment ADD content_new VARBINARY(max) NULL;
GO
UPDATE attachment SET content_new = CONVERT(VARBINARY(max), content);
GO
ALTER TABLE attachment ALTER COLUMN content_new VARBINARY(max) NOT NULL;
GO
ALTER TABLE attachment DROP COLUMN content;
GO
EXEC sp_rename 'attachment.content_new', 'content', 'COLUMN';
GO
```

On SQL Server, replace the generated `alter_column(...)` call with these
statements, each in its own `op.execute(...)` call and without `GO`.
