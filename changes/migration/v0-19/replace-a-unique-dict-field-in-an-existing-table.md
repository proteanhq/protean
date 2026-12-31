---
section: true
order: 280
checklist: migrate-data
---
## Replace a unique dict field in an existing table

[A dict field cannot be unique](#a-dict-field-cannot-be-unique) in 0.19. An
existing table keeps the `UNIQUE` constraint or the unique index on the dict's
column until you migrate it.

- **New deployments**: Nothing to do.
- **`unique=True` removed, and the dict field kept**: Run
  `protean db migrate -m "drop the unique constraint"`, review the revision, and
  run `protean db upgrade`. The generated revision drops the constraint or the
  index, and the dict's column keeps its values.
- **Dict field replaced by a value object**: Copy the stored values before the
  upgrade drops the dict's column, as the steps below show.
- **Custom database model with a unique `JSONB` column on PostgreSQL**: Remove
  `unique=True` from the field, and keep it on the model's column, as in
  `opens = sa.Column(JSONB, unique=True)`. PostgreSQL then still refuses an equal
  dict, and the save raises `TransactionError`. The table needs no migration.

A project with no `migrations/` folder runs `protean db init` first, as
[Adopt migrations on an existing database](../compose-a-domain/schema-migrations.md#adopt-migrations-on-an-existing-database)
shows.

These steps replace `opens: dict[str, int] = field(unique=True)` on a `Shop`
aggregate with `opens: Hours = field(unique=True)`. `Hours` is a value object
with the required fields `mon: int` and `tue: int`.

1. Find the rows whose dict lacks one of the keys, and add the key. Then find the
   rows that share the same `mon` and `tue` values, and change `mon` or `tue` in
   all but one. The old constraint accepts such rows when their dicts differ in
   another key, such as `wed`. On SQLite it also accepts them when only the order
   of the keys differs.
2. Run `protean db migrate -m "replace the unique dict"`. The generated revision
   adds the new columns and drops the dict's column in one step, which loses the
   stored values.
3. Edit `upgrade()` in the revision. Add each new column as nullable, copy the
   values, set `NOT NULL` on each column that the generated revision declares NOT
   NULL, drop the dict's column, and add a unique constraint over the new columns:

    ```python
    # fragment
    def upgrade() -> None:
        with op.batch_alter_table("shop") as batch_op:
            batch_op.add_column(sa.Column("opens_mon", sa.Integer(), nullable=True))
            batch_op.add_column(sa.Column("opens_tue", sa.Integer(), nullable=True))

        shop = sa.table(
            "shop",
            sa.column("id"),
            sa.column("opens", sa.JSON),
            sa.column("opens_mon"),
            sa.column("opens_tue"),
        )
        connection = op.get_bind()
        for row in connection.execute(sa.select(shop.c.id, shop.c.opens)).all():
            if row.opens is not None:
                connection.execute(
                    shop.update()
                    .where(shop.c.id == row.id)
                    .values(opens_mon=row.opens["mon"], opens_tue=row.opens["tue"])
                )

        naming = {"uq": "%(table_name)s_%(column_0_N_name)s_key"}
        with op.batch_alter_table("shop", naming_convention=naming) as batch_op:
            batch_op.alter_column(
                "opens_mon", existing_type=sa.Integer(), nullable=False
            )
            batch_op.alter_column(
                "opens_tue", existing_type=sa.Integer(), nullable=False
            )
            batch_op.drop_constraint("shop_opens_key", type_="unique")
            batch_op.drop_column("opens")
            batch_op.create_unique_constraint(
                "shop_opens_mon_opens_tue_key", ["opens_mon", "opens_tue"]
            )
    ```

    For an optional value object, such as `opens: Hours | None`, leave out the two
    `alter_column()` calls.

    The block replaces only the operations on the `opens` columns and their unique
    constraints. Keep every other operation in the generated `upgrade()`, such as a
    change to the `id` column or to another table.
4. Run `protean db upgrade`.
