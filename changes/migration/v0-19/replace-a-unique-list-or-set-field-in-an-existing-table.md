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
  or set field. Run `protean db migrate`. The generated revision creates the new
  table and drops the old column. Edit `upgrade()` to insert one row for each
  distinct member of each stored value, after it creates the new table and before
  it drops the old column. Give each row an `id` of its own and a `_version` of `0`.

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
    `alter_column()` calls. Keep every other change that the generated revision
    makes to the table.
4. Run `protean db upgrade`.
