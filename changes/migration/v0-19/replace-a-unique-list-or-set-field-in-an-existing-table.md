---
section: true
checklist: migrate-data
---
## Replace a unique list or set field in an existing table

[A list or set field cannot be unique](#a-list-or-set-field-cannot-be-unique) in
0.19. An existing table keeps the `UNIQUE` constraint or the unique index on the
field's column until you migrate it.

- **New deployments**: Nothing to do.
- **`unique=True` removed, and the field kept**: Run
  `protean db migrate -m "drop the unique constraint"`, review the revision, and
  run `protean db upgrade`. The generated revision drops the constraint or the
  index, and the column keeps its values.
- **List replaced by a value object**: Copy the stored values before the upgrade
  drops the list's column, as
  [the steps below](#copy-the-list-into-a-value-object) show.
- **List or set replaced by one record per member**: Declare the new aggregate, as
  [`unique`](../../reference/fields/arguments.md#unique) shows, and remove the list
  or set field. Copy the stored members before the upgrade drops the old column, as
  [the last steps below](#copy-each-member-into-a-record-of-its-own) show.

A project with no `migrations/` folder runs `protean db init` first, as
[Adopt migrations on an existing database](../compose-a-domain/schema-migrations.md#adopt-migrations-on-an-existing-database)
shows.

### Copy the list into a value object

These steps replace `hours: list[int] = field(unique=True)` on a `Shift` aggregate
with `hours: Span = field(unique=True)`. `Span` is a value object with the required
fields `low: int` and `high: int`.

1. Find the rows whose list does not hold exactly two items, and correct each one.
   Leave no two rows with the same two items in the same order.
2. Run `protean db migrate -m "replace the unique list"`. The generated revision
   adds the new columns and drops the list's column in one step, which loses the
   stored values.
3. Edit `upgrade()` in the revision. Add each new column as nullable, copy the
   values, set `NOT NULL` on each column that the generated revision declares NOT
   NULL, drop the list's column, and add a unique constraint over the new columns:

    ```python
    # fragment
    def upgrade() -> None:
        with op.batch_alter_table("shift") as batch_op:
            batch_op.add_column(sa.Column("hours_low", sa.Integer(), nullable=True))
            batch_op.add_column(sa.Column("hours_high", sa.Integer(), nullable=True))

        shift = sa.table(
            "shift",
            sa.column("id"),
            sa.column("hours", sa.JSON),
            sa.column("hours_low"),
            sa.column("hours_high"),
        )
        connection = op.get_bind()
        for row in connection.execute(sa.select(shift.c.id, shift.c.hours)).all():
            if row.hours is not None:
                low, high = row.hours
                connection.execute(
                    shift.update()
                    .where(shift.c.id == row.id)
                    .values(hours_low=low, hours_high=high)
                )

        naming = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}
        with op.batch_alter_table("shift", naming_convention=naming) as batch_op:
            batch_op.alter_column(
                "hours_low", existing_type=sa.Integer(), nullable=False
            )
            batch_op.alter_column(
                "hours_high", existing_type=sa.Integer(), nullable=False
            )
            batch_op.drop_constraint("shift_hours_key", type_="unique")
            batch_op.drop_column("hours")
            batch_op.create_unique_constraint(
                "shift_hours_low_hours_high_key", ["hours_low", "hours_high"]
            )
    ```

    On PostgreSQL, a list that declares its item type is an array column. Write
    `sa.column("hours", sa.ARRAY(sa.Integer()))` there in place of `sa.JSON`.

    For an optional value object, such as `hours: Span | None`, leave out the two
    `alter_column()` calls.

    The block replaces only the operations on the `hours` columns and their unique
    constraints. Keep every other operation in the generated `upgrade()`, such as a
    change to the `id` column or to another table.
4. Run `protean db upgrade`.

### Copy each member into a record of its own

These steps replace `members: list[str] = field(unique=True)` on a `Team` aggregate
with the `Membership` aggregate that
[`unique`](../../reference/fields/arguments.md#unique) shows.

1. Run `protean db migrate -m "one record per member"`. The generated revision
   creates the `membership` table and then drops the `members` column, which loses
   the stored values.
2. Edit `upgrade()` in the revision. After the `membership` table is created and
   before the `members` column is dropped, insert one row for each distinct member:

    ```python
    # fragment
    from uuid import uuid4

    team = sa.table("team", sa.column("id"), sa.column("members", sa.JSON))
    membership = sa.table(
        "membership",
        sa.column("id"),
        sa.column("team_id"),
        sa.column("user_id"),
        sa.column("_version"),
    )
    connection = op.get_bind()
    for row in connection.execute(sa.select(team.c.id, team.c.members)).all():
        for member in set(row.members or []):
            connection.execute(
                membership.insert().values(
                    id=str(uuid4()), team_id=row.id, user_id=member, _version=0
                )
            )
    ```

    On PostgreSQL, write `sa.column("members", sa.ARRAY(sa.String()))` in place of
    `sa.JSON`.

    The block generates the `id` for the default `identity_type`, `string`. With
    `identity_type = "uuid"`, both `id` columns are UUID columns. Make these changes,
    so that each `id` is stored in the form the repository looks up:

    - In both tables, write
      `sa.column("id", protean.adapters.database.sqlalchemy.GUID())` in place of
      `sa.column("id")`. The generated revision already imports the module.
    - Write `id=uuid4()` in place of `id=str(uuid4())`.
    - Write `team_id=str(row.id)` in place of `team_id=row.id`.
3. Run `protean db upgrade`.
