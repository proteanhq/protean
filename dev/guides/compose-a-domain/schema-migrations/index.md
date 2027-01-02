# Run Schema Migrations

DDD CQRS ES

A schema migration is a versioned script that changes the tables in a database. Protean writes and runs these scripts with [Alembic](https://alembic.sqlalchemy.org/), through the `protean db` commands. This guide follows one change from the dev box, through CI, to production.

`protean db setup` creates the tables that are missing and never changes a table that exists. Once a database holds data, a new field needs a migration.

Migrations work on the `postgresql`, `sqlite`, `mssql` and `mysql` providers. The extras of the same name install Alembic. The memory and Elasticsearch providers have no migrations.

______________________________________________________________________

## Change a table on the dev box

Run the commands from the project root, the folder that holds the domain. Each command finds the domain there, as `--domain` defaults to the current folder.

Point the dev box at a database of the same kind as production, with the same settings that add tables, such as the outbox. Autogenerate writes only what the dev database's dialect and settings declare: on SQLite, a migration leaves out an index declared for PostgreSQL, and a disabled outbox has no table. If the dev database already holds tables and has no migration history, first follow [Adopt migrations on an existing database](#adopt-migrations-on-an-existing-database). Otherwise the first migration holds only the change, not the tables.

Create the migrations folder for the `default` provider once per project:

```
protean db init
```

The command writes `migrations/alembic.ini`, `migrations/env.py`, a template and an empty `migrations/versions/` folder. A project that [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/#schema-migrations) created on the `postgresql`, `sqlite` or `mssql` database already has the folder.

Change the model, for example add a field to an aggregate, and write a migration for the change:

```
protean db migrate -m "add price to product"
```

The command compares the domain's tables with the dev database, writes a file into `migrations/versions/` and prints its path. When nothing differs, it prints `No changes detected; no migration written.` and writes no file.

Read the file before you go on. It holds an `upgrade()` function that makes the change and a `downgrade()` function that undoes it. Fix what autogenerate got wrong; the next section lists what it misses. Then commit the file in the same commit as the model change.

Apply the migration to the dev database:

```
protean db upgrade
```

To undo the last migration on the dev box, run `protean db downgrade -1`, edit the file, and run `protean db upgrade` again.

`protean new` writes three Makefile targets that run `protean db migrate`, `protean db upgrade` and `protean db check`. It writes them only for a project on the `postgresql`, `sqlite` or `mssql` database.

```
make db-migrate m="add price to product"  # protean db migrate -m "..."
make db-upgrade                           # protean db upgrade
make db-check                             # protean db check
```

______________________________________________________________________

## Know what autogenerate cannot do

`protean db migrate` uses Alembic's autogenerate feature. It compares the tables the domain declares with the tables in the database, and it reads nothing else. Every migration file needs a review, because:

- **A renamed field shows as a drop and an add.** Rename a field, and the migration drops the old column and adds a new, empty one. The data is lost. Replace the two operations with `op.alter_column(..., new_column_name=...)`. On SQLite, autogenerate writes column changes inside a `with op.batch_alter_table(...) as batch_op:` block; there, write `batch_op.alter_column(..., new_column_name=...)`. A rename breaks the instances that still run during a rolling deploy. See [Keep the schema compatible with the running code](#keep-the-schema-compatible-with-the-running-code).
- **A renamed aggregate shows as a new table.** Rename an aggregate, and the migration creates a new, empty table and leaves the old one in place. Replace `op.create_table(...)` with `op.rename_table(old_name, new_name)`.
- **A rename needs the inverse rename in `downgrade()`.** For both renames, replace the operations in `downgrade()` as well, with the rename from the new name back to the old one. Otherwise the downgrade drops the table or the column and loses its data. Check the index operations in both functions too.
- **Some changes go undetected.** A changed server default is not compared. Some type changes are missed, depending on the database. Alembic lists these in its [autogenerate documentation](https://alembic.sqlalchemy.org/en/latest/autogenerate.html#what-does-autogenerate-detect-and-what-does-it-not-detect).
- **Data migrations are written by hand.** Autogenerate changes the schema only. To fill a new column from an old one, or to split a column, add the `op.execute(...)` statements to the file yourself.
- **MySQL and SQLite keep the DDL that ran before a failure.** Alembic runs them without transactional DDL. A migration that fails half-way leaves its earlier statements applied, and the database is between two revisions. Keep each migration on these databases small, so a failure is easy to repair by hand. PostgreSQL and SQL Server run DDL in a transaction, and `protean db upgrade` applies all pending migrations in one transaction. A failure there rolls back every migration of that run, including the ones that had already succeeded.

For a change autogenerate cannot write, such as a data migration on its own, create an empty migration with Alembic and fill in `upgrade()` and `downgrade()`:

```
alembic -c migrations/alembic.ini revision -m "split full name"
```

______________________________________________________________________

## Keep tests on `create_all` and check migrations in CI

Tests do not run migrations. The test fixtures and `protean db setup` create the tables straight from the model with SQLAlchemy's `create_all`, which is fast and needs no migration history. See [Setting Up and Tearing Down Databases for Tests](https://docs.proteanhq.com/dev/patterns/setting-up-and-tearing-down-database-for-tests/index.md).

CI checks that the committed migrations match the model. Point the domain at a database with no tables, then run:

```
protean db upgrade
protean db check
```

`protean db upgrade` applies every migration, so a broken migration fails the job. `protean db check` then compares the database with the model and exits with one of three codes:

| Code | Meaning                                                                                           |
| ---- | ------------------------------------------------------------------------------------------------- |
| `0`  | The database matches the table definitions.                                                       |
| `1`  | The database differs, so a model change has no migration. The differences are on stdout.          |
| `2`  | The command could not compare, for example the database is unreachable. The message is on stderr. |

On exit 1, run `protean db migrate` on the dev box and commit the file. A project that `protean new` created on the `postgresql`, `sqlite` or `mssql` database already has this CI step. The step runs once `migrations/versions/` holds a file. It runs after the tests, on the test database, once the test fixtures have dropped their tables; see [Schema migrations](https://docs.proteanhq.com/dev/reference/cli/project/new/#schema-migrations).

______________________________________________________________________

## Apply migrations to production

Pick one of three paths. The first two apply the committed migration files. The third hands the table definitions to another tool. On every path, keep the schema compatible with the code that is still running.

### Print the SQL and run it by hand

Use this path when a database administrator reviews and runs every change. Print the SQL from the revision production is at to the latest one:

```
PROTEAN_ENV=production protean db upgrade <current>:head --sql > upgrade.sql
```

The command writes the SQL for the database that the current environment configures, so set `PROTEAN_ENV` to select the production overlay.

`<current>` is the revision production is at, the value in its `alembic_version` table. With `--sql`, the command does not connect to the database, so it cannot read that revision itself. Without the range, it prints the script for an empty database, which creates every table from the first migration on. Always pass the range for a database that has tables. After the SQL of each migration, the script updates `alembic_version`, so the database records the revision it is at once the script has run.

Review `upgrade.sql` and run it with the database's own client. On SQLite, run the script in one transaction:

```
sqlite3 -bail shop.db BEGIN ".read upgrade.sql" COMMIT
```

`shop.db` is the database file. The script starts no transaction of its own. `-bail` stops the shell at the first error. SQLite then rolls back the whole script, and the database is unchanged.

On SQLite, autogenerate writes a change to a column or a unique constraint inside `op.batch_alter_table(...)`. A block that makes only these changes prints its SQL:

- It creates or drops an index.
- It adds a plain column. A plain column is not a generated column, and it has no foreign key or unique constraint. Its type creates no check constraint. `sa.Boolean(create_constraint=True)` is a type that does. Its server default, if it has one, is a string such as `"0"` and not a SQL expression such as `sa.text("0")`.

For most other changes, Alembic copies the table. It has to read the table from the database first, and with `--sql` it cannot. The command exits 1 with an error that starts `This operation cannot proceed in --sql mode` and names the `copy_from` argument. The database is unchanged. `upgrade.sql` is incomplete and ends with the error, so delete the file.

Take one of two ways forward:

- Pass the table to the block as `copy_from=`, then print the SQL again.
- [Run `protean db upgrade` from the deploy job](#run-protean-db-upgrade-from-the-deploy-job). That command connects to the database and needs no `copy_from=`. Take this way for a table with a `Decimal` field. The `sqlite3` shell [lacks the collation](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#other-tools) that the copy of such a table names.

This migration widens `product.name` from 50 to 100 characters. `copy_from=` takes the table as it is before the change:

```
import sqlalchemy as sa
from alembic import op

revision = "b68c1605d74a"
down_revision = "897f0b6e51e6"

product_before = sa.Table(
    "product",
    sa.MetaData(),
    sa.Column("name", sa.String(length=50), nullable=True),
    sa.Column("price", sa.Integer(), nullable=True),
    sa.Column("id", sa.String(length=36), autoincrement=False, nullable=False),
    sa.Column("_version", sa.Integer(), nullable=True),
    sa.PrimaryKeyConstraint("id"),
    sa.UniqueConstraint("id"),
)


def upgrade() -> None:
    with op.batch_alter_table("product", copy_from=product_before) as batch_op:
        batch_op.alter_column(
            "name",
            existing_type=sa.String(length=50),
            type_=sa.String(length=100),
            existing_nullable=True,
        )
```

List every column, constraint and index the table has. Give each column its exact type, its nullability and its server default. Take them from the `op.create_table(...)` call, from the `create_index(...)` calls in the same file, from the `op.execute(...)` calls there that create an index, and from every later migration of that table. An `Index.from_sql` index is in an `op.execute(...)` call. When several blocks change one table, pass each block the table as the block before it leaves it. When a block drops a unique constraint, give that constraint in the table the `name=` that `batch_op.drop_constraint(...)` uses.

When the block in `downgrade()` copies the table, it needs its own `copy_from=` before `protean db downgrade --sql` can print its SQL. Pass it the table as it is after the upgrade.

A connected `protean db upgrade` also reads the table from `copy_from=` and not from the database. Without a warning, the upgrade deletes each column you leave out, with its data. It also drops each constraint you leave out. An index you leave out is lost too, unless the migration creates it again after the block. `protean db migrate` writes that step for some indexes. The [`protean db migrate` reference](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-migrate) lists them.

### Run `protean db upgrade` from the deploy job

Use this path when the deploy job may change the schema. Run the command once per deploy, before the new code starts:

```
PROTEAN_ENV=production protean db upgrade
```

`PROTEAN_ENV` selects the production overlay of `domain.toml`; see [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/#environment-overlays). Run the command from one job, not from every application instance, so two instances never apply the same migration at the same time.

### Feed your own migration tool

Use this path when the team runs a migration tool of its own. Every SQL provider has a public `metadata` property. It returns the SQLAlchemy `MetaData` that holds every table the provider owns, and the tool reads the table definitions from it:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    price: int | None = None


domain.init()

with domain.domain_context():
    metadata = domain.databases["default"].metadata
    tables = {
        table.name: sorted(column.name for column in table.columns)
        for table in metadata.sorted_tables
    }

print(tables)  # {'product': ['_version', 'id', 'name', 'price']}
```

Reading the property does not connect to the database, but `domain.init()` does, so the database must be reachable. Read the property after `domain.init()`, inside a domain context. The [database adapters reference](https://docs.proteanhq.com/dev/reference/adapters/database/#read-the-tables-a-sql-provider-owns) lists which tables it holds.

The tool does not run the committed migration files. A data migration or a backfill written in one of them has to be written again in the tool.

### Keep the schema compatible with the running code

During a rolling deploy, instances of the old release keep serving requests after the migration has run. The hazard is the same on all three paths. Old instances break when a migration makes one of these changes:

- It renames or drops a column or table. Old instances still map the old name, so their queries on that table fail. A query narrowed with `.only(...)` fails only when it names the missing column.
- It adds a `NOT NULL` column with no database default. Old instances leave the column out of their inserts, so the database rejects each insert.
- It narrows a column type or adds a unique constraint. Rows that the old code writes can break the new rule.

To rename a field without a database rename, keep the column name in a database model. See [Mapping to a different storage name](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#mapping-to-a-different-storage-name).

For any other incompatible change, use expand-and-contract. It splits one change into compatible steps, one deploy for each. To replace a column with a new one:

1. Add the new column as an additive change. Declare the new field with `| None` and a `None` default, so the field maps to a nullable column. Each existing row holds `NULL` in the new column until step 3 fills it. A field that refuses `None`, such as `count: int = 0`, raises `ValidationError` when Protean loads such a row. The default applies in Python only, so the column gets no database default.
1. Deploy code that writes both the old and the new column and still reads the old one. In the same release, declare the old field with `| None` and a `None` default, so that a later release can stop writing it.
1. Once no instance of the release before step 2 runs, backfill the new column from the old one, for every row.
1. Deploy code that reads the new column and still writes both columns. Instances of the step 2 release still read the old column during this rollout, so every write has to keep it current.
1. Once no instance of the step 2 release runs, deploy code that reads and writes only the new column and no longer declares the old field, with the migration that drops the old column. Instances of the step 4 release still select and write that column during the rollout. Before the rollout, run `protean db upgrade <revision>` up to the migration before the drop. Run `protean db upgrade` once the rollout completes.

When the new field must always hold a value, remove its `| None` and its `None` default in a later release, after step 3 has filled every row. Ship that release with the migration that makes the column `NOT NULL`.

An environment that is several releases behind takes the steps one deploy at a time. Upgrade it to each step's revision in turn, never straight to `head`.

The alternative is to stop every instance of the old release before you run a migration that the old release cannot read.

______________________________________________________________________

## Adopt migrations on an existing database

A database that `protean db setup` created has its tables and no migration history. Bring it under migrations in two steps:

1. Write the initial migration against an empty dev database. Point the domain at a database with no tables, run `protean db init` and then `protean db migrate -m "initial schema"`. The migration creates every table.

1. Mark the existing database as already at that revision. Point the domain at the existing database and run Alembic's `stamp` command:

   ```
   alembic -c migrations/alembic.ini stamp head
   ```

   `stamp` writes the revision into `alembic_version` and changes no table.

Protean has no `stamp` command of its own. Alembic's `stamp` reads the same `migrations/alembic.ini`. From then on, run `protean db upgrade` on that database.

`stamp` does not compare the tables with the migration. Before the stamp, compare the existing tables with the ones the initial migration creates, and fix every difference by hand. After the stamp, `protean db check` reports the differences autogenerate detects. It does not compare server defaults or partial-index conditions.

Do not mix `protean db setup` and migrations on one database. `setup` creates tables without recording a revision, so a later `protean db upgrade` tries to create the same tables again and fails. Tests keep `setup`, and every other database uses `upgrade`.

______________________________________________________________________

## Give each provider its own folder

A domain with more than one database provider keeps one migrations folder per provider:

```
[databases.default]
provider = "sqlite"
database_uri = "${DATABASE_URL|sqlite:///shop.db}"

[databases.reporting]
provider = "sqlite"
database_uri = "${REPORTING_DATABASE_URL|sqlite:///reporting.db}"
```

Create a folder for the second provider with `--provider` and `--directory`, and pass the folder to the later commands:

```
protean db init --provider=reporting --directory=migrations/reporting
protean db migrate -m "create report tables" --directory=migrations/reporting
protean db upgrade --directory=migrations/reporting
```

`init` records the provider's name in the folder's `alembic.ini`. The later commands read it from there, so they take `--directory` and no `--provider`:

```
# migrations/reporting/alembic.ini
protean_domain = .
protean_provider = reporting
protean_root = %(here)s/../..
```

Point each provider at its own database or schema. Alembic records the revision in an `alembic_version` table in that database or schema, so two providers on one schema overwrite each other's revision.

______________________________________________________________________

## Drop tables by hand

A migration only touches the tables the provider owns. `protean db migrate` never drops a table that the domain does not declare, and `protean db check` never reports one. A table that another application writes stays as it is, and so does Alembic's own `alembic_version` table. A table is matched by its schema and its name, so a table in another schema with the name of a declared table is left alone too.

For the same reason, removing an aggregate does not drop its table. To drop it, write a migration by hand with `alembic revision`, as above, and call `op.drop_table(...)` in its `upgrade()`.

______________________________________________________________________

## Write a changed raw index by hand

An index declared with [`Index.from_sql`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#indexfrom_sql) goes into the migration that creates its table. A named raw index added to an existing table gets a migration that creates it by name. An index declared for another database is left out.

Give every raw index a `name=`. On SQLite, a change to a column or a unique constraint makes Alembic copy the table, and the copy loses each expression index. The migration creates a named raw index again after the copy. It does not create an unnamed one again, and `protean db check` does not report the missing index. For an existing unnamed raw index, set `name=` to the name its SQL gives the index.

The migration runs the SQL of a raw index as written. For a table in a schema other than the provider's, the SQL must name that schema, as in SQLite's `CREATE INDEX reporting.ix_archive_title ON archive (title)` or PostgreSQL's `CREATE INDEX ix_archive_title ON reporting.archive (title)`. Without it, the index goes on the table of that name the database finds first.

Autogenerate compares raw indexes by name only. Change the SQL of a raw index and keep its name, and `protean db migrate` sees no change. Write that migration by hand: drop the index and create it again with the new SQL.

______________________________________________________________________

## Write a changed partial-index condition by hand

Autogenerate does not compare the `where=` condition of a [partial index](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/#partial-indexes). Change the condition and `protean db migrate` sees no change. Write the migration by hand: drop the index and create it again with the new condition.

______________________________________________________________________

## Know where `protean upgrade --check` fits

[`protean upgrade --check`](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md) with `--domain` reports what needs attention when you move to a newer Protean release. For a change to Protean's own tables, such as `outbox`, it prints the SQL to run.

With migrations, Protean's own tables are part of the provider's `metadata` when the domain uses them, for example the `outbox` table when the outbox is enabled. A change to their columns or indexes arrives in your next `protean db migrate` like any model change. Autogenerate writes only the schema change. When a change needs existing rows filled first, such as `OUTBOX_TARGET_BROKER_NULLABLE`, copy the backfill SQL that `protean upgrade --check` prints into the migration's `upgrade()`, before the schema change. On SQLite, `protean upgrade --check` prints no SQL for that change, so write the `UPDATE` that fills the NULL rows yourself, before the `batch_alter_table` block. `protean upgrade --check` also stays for teams that do not use migrations, and its other checks apply to every team.

______________________________________________________________________

See also

- [`protean db`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md): Every command and option used on this page.
- [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md): Environment overlays and adapter configuration.
- [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md): Index options and dialect support.
