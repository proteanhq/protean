---
section: true
order: 290
checklist: migrate-data
---
## A unique value object gets a database constraint

When a value object has two or more fields that are not `@computed`, a field with
`unique=True` that holds it gets a `UNIQUE` constraint over their columns on every
SQL database. When every field is `@computed`, there is no constraint, and the
repository check alone applies. A value object with one field that is not
`@computed` gets a unique column. A
[custom database model](../change-state/database-models.md) that
declares this one column without renaming it must set `unique=True` on it. With
the constraint, two saves that run at the same time can no longer store the same
value. The database refuses the second, and the save raises `TransactionError`. A
duplicate that the repository finds first still raises `ValidationError`.

`domain.init()` raises `IncorrectUsageError`, on every database, when a field of
the unique value object that is not `@computed`:

- accepts `None`
- holds another value object, a dict, a list or a set
- is annotated `str` with no `max_length`, or with a class whose `serializer`
  returns `str`

[`unique`](../../reference/fields/arguments.md#unique) states the whole rule. To pass the
check, change the value object:

- Make each of these fields required, as in `number: str = field(max_length=15)`.
- Replace a field whose `serializer` returns `str` with a `str` field that has a
  `max_length`.
- When a field must stay optional or hold a collection, move the fields that
  identify the value into a value object of their own, and set `unique=True` on
  that one.

MySQL, MariaDB and SQL Server cannot index a column with no bounded length. On
these databases, Protean raises `IncorrectUsageError` when it generates such a
column for a field of the unique value object:

- a `bytes` field
- an Enum field with `str` values

On MySQL and MariaDB, Protean also raises it when
[the widths of the columns](../../reference/adapters/database/mysql.md#string-columns-used-as-keys)
add up to more than 3072 bytes. To fix either error, declare a bounded type that
fits the key for the column in a custom database model, or move the field out of the
unique value object.

Then add the constraint to each existing table. A project with no `migrations/`
folder runs `protean db init` first, as
[Adopt migrations on an existing database](../compose-a-domain/schema-migrations.md#adopt-migrations-on-an-existing-database)
shows.

- **New deployments**: Nothing to do.
- **Existing SQL tables, annotated field**: In 0.18, a field such as
  `phone: Phone = field(unique=True)` was one pickled column. Follow the steps in
  [A value object field takes only a value object](#a-value-object-field-takes-only-a-value-object),
  which copy its values into the new columns. The generated revision drops the
  pickled column, so an unedited revision loses the values. It also creates the
  unique constraint, except on SQL Server. Create the constraint after the copy, and
  on SQL Server add the `op.create_unique_constraint()` call shown below. The upgrade
  fails when two rows hold the same value, so change the value in all but one first.
- **Existing SQL tables, `ValueObject()` field**: In 0.18, a field such as
  `phone = ValueObject(Phone, unique=True)` already had one column for each field of
  `Phone`. These steps use that field on a `Contact` aggregate. `Phone` has the
  required fields `country_code` and `number`.

    1. Find the rows where only one of `phone_country_code` and `phone_number` is
       empty. Fill the empty column, or clear both.
    2. Find the rows that share the same `phone_country_code` and `phone_number`.
       Change or clear the value in all but one. On SQL Server, at most one row of
       the table can have both columns empty.
    3. Write the revision. On SQLite, PostgreSQL, MySQL and MariaDB, run
       `protean db migrate -m "unique phone"`, and review the revision. It creates the
       constraint `contact_phone_country_code_phone_number_key`.

        On SQL Server, `protean db migrate`
        [misses unique constraints](../../reference/cli/data/database.md#protean-db-migrate), and
        writes no revision when nothing else changed. Create an empty revision with
        `alembic -c migrations/alembic.ini revision -m "unique phone"`, and fill in
        both functions:

        ```python
        # fragment
        def upgrade() -> None:
            op.create_unique_constraint(
                "contact_phone_country_code_phone_number_key",
                "contact",
                ["phone_country_code", "phone_number"],
            )


        def downgrade() -> None:
            op.drop_constraint(
                "contact_phone_country_code_phone_number_key", "contact", type_="unique"
            )
        ```

    4. Run `protean db upgrade`.

- **Memory and Elasticsearch**: Neither has the constraint. The repository check
  still runs before each save.

SQL Server counts two empty values as equal in a unique constraint. An optional
unique value object can be `None` in only one row there, the same as any optional
unique field.
