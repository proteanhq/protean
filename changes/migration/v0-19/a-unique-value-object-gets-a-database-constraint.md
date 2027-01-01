---
section: true
order: 290
checklist: migrate-data
---
## A unique value object gets a database constraint

A field with `unique=True` that holds a value object now gets a
[`UNIQUE` constraint](../../reference/fields/arguments.md#unique) over the columns of the value
object on every SQL database. Two saves that run at the same time can no longer store
the same value. The database refuses the second, and the save raises
`TransactionError`. A [custom database model](../change-state/database-models.md) that
declares the one column of a value object without renaming it must set `unique=True` on
it. A value object whose fields are all `@computed` gets no constraint, and only the
repository checks it.

On SQL Server, only one row can hold `None` in an optional unique value object field.

`domain.init()` now raises `IncorrectUsageError` when a field of the unique value object
breaks [the rule of `unique`](../../reference/fields/arguments.md#unique). To pass the check,
change the value object:

- Make each of these fields required, as in `number: str = field(max_length=15)`.
- Replace a field whose `serializer` returns `str` with a `str` field that has a
  `max_length`.
- When a field must stay optional or hold a collection, move the fields that
  identify the value into a value object of their own, and set `unique=True` on
  that one.

On MySQL, MariaDB and SQL Server, Protean raises it too for a column that
[cannot be a key](../../reference/fields/arguments.md#unique). On MySQL and MariaDB, it also raises when
[the widths of the columns](../../reference/adapters/database/mysql.md#string-columns-used-as-keys)
add up to more than the limit of a key. To fix either error, declare a bounded type that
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
