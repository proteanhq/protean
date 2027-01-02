# `protean db`

The `protean db` command group manages database schema and data for a Protean domain. All commands accept a `--domain` option to specify the domain module path (defaults to the current directory).

To change tables with migrations from the dev box to production, follow [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md).

## Commands

| Command                | Description                                          | Confirmation |
| ---------------------- | ---------------------------------------------------- | ------------ |
| `protean db setup`     | Create all database tables                           | No           |
| `protean db drop`      | Drop the domain's tables                             | Yes          |
| `protean db truncate`  | Delete all rows, preserve schema                     | Yes          |
| `protean db init`      | Create the migrations folder for one provider        | No           |
| `protean db migrate`   | Write a migration for the model's changes            | No           |
| `protean db upgrade`   | Apply migrations to the database                     | No           |
| `protean db downgrade` | Revert migrations in the database                    | No           |
| `protean db check`     | Report tables that differ from the table definitions | No           |

## `protean db setup`

Creates all database artifacts (tables, indexes, constraints) for every managed provider. This includes tables for aggregates, entities, projections, and outbox (if enabled). It skips a provider that sets `managed = false`. With the `sql` event store, it also creates the store's `messages` and `snapshots` tables.

```
protean db setup --domain=my_domain
```

Run this before starting the server for the first time. The command creates the tables that are missing and does not alter an existing table. After a change to the columns of an existing table, run [`protean db migrate`](#protean-db-migrate) and [`protean db upgrade`](#protean-db-upgrade).

**Options**

| Option     | Description        | Default                 |
| ---------- | ------------------ | ----------------------- |
| `--domain` | Domain module path | `.` (current directory) |

## `protean db drop`

Drops the tables of the domain's aggregates, entities and projections, its `outbox` table and its `processed_message` table, and deletes their rows. It finds each table by the name the domain declares now, so it leaves every other table in the database, such as the old table of an aggregate you renamed. It skips these tables in a provider that sets `managed = false`.

With the `sql` event store, the command first drops the store's `messages` and `snapshots` tables. That deletes every stored event, also when the store has its own `database_uri` and when its provider sets `managed = false`. If a later drop fails, the events are already deleted. The confirmation prompt names the stored events only for the `sql` event store.

Domains that share a database share the `outbox`, `processed_message`, `messages` and `snapshots` tables. A drop from one domain removes them for every domain.

The command leaves Alembic's `alembic_version` table, so a later `protean db upgrade` starts from the last applied migration and does not create the dropped tables again. On a database under migrations, run `protean db downgrade base` to remove the tables.

```
# Interactive — prompts for confirmation
protean db drop --domain=my_domain

# Non-interactive — skips confirmation
protean db drop --domain=my_domain --yes
```

**Options**

| Option        | Description              | Default                 |
| ------------- | ------------------------ | ----------------------- |
| `--domain`    | Domain module path       | `.` (current directory) |
| `--yes`, `-y` | Skip confirmation prompt | `False`                 |

## `protean db truncate`

Deletes all rows from every table while preserving the schema. This is faster than dropping and recreating tables, and is useful for resetting data between test runs or during development.

```
# Interactive — prompts for confirmation
protean db truncate --domain=my_domain

# Non-interactive — skips confirmation
protean db truncate --domain=my_domain --yes
```

**Options**

| Option        | Description              | Default                 |
| ------------- | ------------------------ | ----------------------- |
| `--domain`    | Domain module path       | `.` (current directory) |
| `--yes`, `-y` | Skip confirmation prompt | `False`                 |

## `protean db init`

Creates the folder that holds the schema migrations of one database provider. A migration is a versioned script that changes the schema. Protean runs them through [Alembic](https://alembic.sqlalchemy.org/), which the `postgresql`, `postgresql-psycopg2`, `sqlite`, `mssql` and `mysql` extras install.

```
protean db init --domain=my_domain
```

The command writes these files into the folder:

| Path             | Content                                                                                                                                              |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `alembic.ini`    | Alembic's settings. `protean_domain` records the domain path, `protean_provider` the provider name and `protean_root` the folder the command ran in. |
| `env.py`         | Two lines that call Protean's `run_migrations`. It loads the domain and runs the migrations on the provider's database.                              |
| `script.py.mako` | The template for new migration scripts.                                                                                                              |
| `versions/`      | An empty folder for the migration scripts.                                                                                                           |

Plain `alembic` commands work on the folder:

```
alembic -c migrations/alembic.ini current
alembic -c migrations/alembic.ini stamp head
```

The commands work from any folder. Protean resolves a relative `protean_domain`, and a relative SQLite database URL, from `protean_root`. `protean_domain` records the `--domain` value, or the `PROTEAN_DOMAIN` environment variable when it is set. When `PROTEAN_DOMAIN` is set during a plain `alembic` run, its value is used in place of `protean_domain`.

A plain `alembic` run makes the same checks on the provider as `protean db init`.

A project that [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/#schema-migrations) creates on the `postgresql`, `sqlite` or `mssql` database already has this folder, for the `default` provider.

The command refuses, and writes nothing, when:

- The provider does not declare the `SCHEMA_MIGRATIONS` capability. The memory and Elasticsearch providers do not. The message lists the configured providers that do.
- The provider sets `managed = false`. Protean does not change the schema of an unmanaged database.
- The folder exists and is not empty, or a file sits at its path. An existing empty folder is used.

It also stops when `--provider` names a provider the domain does not configure, when Alembic is not installed, and when the folder cannot be written. The message for a missing Alembic names the extra to install. When a write fails part-way, the command removes the files it wrote.

**Options**

| Option        | Description                        | Default                 |
| ------------- | ---------------------------------- | ----------------------- |
| `--domain`    | Domain module path                 | `.` (current directory) |
| `--provider`  | Name of the database provider      | `default`               |
| `--directory` | Folder to create the migrations in | `migrations`            |

Each provider gets its own folder. For a second provider, pass both options:

```
protean db init --provider=analytics --directory=migrations/analytics
```

## `protean db migrate`

Compares the domain's tables with the provider's database and writes a migration script for the differences into `versions/`. Alembic's autogenerate feature does the comparison.

```
protean db migrate -m "add price to product" --domain=my_domain
```

The command prints the path of the file it wrote. When the database already matches the domain, it prints `No changes detected; no migration written.`, writes no file and exits 0.

The migration covers the tables, columns, column types, indexes and unique constraints of the provider's aggregates, entities and projections. A `sql` event store with no `database_uri` of its own shares the `default` database. The migration of that database and `protean db check` then cover the store's `messages` and `snapshots` tables too. An event-sourced aggregate has no table, so a migration never creates one for it. A table in the database that the domain does not declare is left alone: the migration does not drop it. On SQLite, the migration changes a column, or adds or removes a unique constraint, by copying the table, because SQLite cannot make most of these changes in place. When the copy fails, such as on rows that break a new unique constraint, the upgrade leaves a table named `_alembic_tmp_<table>` behind. Drop that table before you run the upgrade again.

A unique constraint declared with `unique=True` has no name in the model. When the migration adds one to an existing table, it names the constraint `<table>_<columns>_key`, such as `product_sku_key`, and the downgrade drops the constraint by that name. When that name is longer than the database's identifier limit, the migration cuts it short and ends it with a hash of the full name. When `unique=True` is removed from a field and the constraint has a name in the database, the migration drops the constraint by that name. A table the migration creates holds its `unique=True` constraints inside the table definition, unnamed.

On SQLite, a `unique=True` constraint made inside the table definition has no name in the database. The migration finds the one you removed by its columns. The upgrade copies the table without that constraint and keeps the rows. The copy names every other unnamed unique constraint of the table `<table>_<columns>_key`, unless you pass the table to the batch block as `copy_from=`. The downgrade adds the removed constraint again under a name of that form.

On SQLite, `protean db migrate` stops with an error when it adds or removes a unique constraint and the table would hold two unique constraints with the same name. The error names their columns, and the command writes no file.

The migration misses a unique constraint change on SQL Server. Alembic cannot read unique constraints from that database, so the migration writes no change when a field gains or loses `unique=True`. On PostgreSQL, a constraint name must differ from the name of every table and index in the schema. The upgrade fails when the generated name is already taken, such as by table `order` with a unique `line_sku` beside table `order_line` with a unique `sku`.

An index declared with `Index.from_sql` for the provider's database goes into the migration that creates its table. A named one added to an existing table gets a migration that creates it, and the downgrade drops it. An index declared for another database is left out. Only the statement of an unnamed `Index.from_sql` index gives its name, so on a table that declares one, the migration drops no index. Drop an index you remove from such a table by hand.

The table copy on SQLite loses an expression index and the DESC order of an index column. The migration rebuilds these indexes after each copy. In the upgrade, it drops and creates again each named `Index.from_sql` index, each index with a `desc=` column and each [sort index](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/#sort-indexes). It does the same for each partial index whose condition reads a `Decimal` column that the upgrade [converts to text](https://docs.proteanhq.com/dev/guides/migration/v0-19/#convert-the-column). The column's type can come from the field or from a custom model. The upgrade cannot rebuild an unnamed `Index.from_sql` index, so a table copy can lose it. Give each one on SQLite a `name=`. In the downgrade, it drops and creates again each index the table had before the migration, from the statement SQLite stored for it.

Autogenerate does not detect these changes, so write the migration by hand:

- A changed `Index.from_sql` statement that keeps its name. The command compares these indexes by name only.
- A changed `where=` condition of a partial index.

Read each migration before you apply it. Alembic lists more changes it cannot detect, such as a renamed table or column, in its [autogenerate documentation](https://alembic.sqlalchemy.org/en/latest/autogenerate.html#what-does-autogenerate-detect-and-what-does-it-not-detect).

**Options**

| Option            | Description                                                  | Default                 |
| ----------------- | ------------------------------------------------------------ | ----------------------- |
| `--message`, `-m` | What the migration changes, used in its file name. Required. |                         |
| `--domain`        | Domain module path                                           | `.` (current directory) |
| `--directory`     | Folder that holds the provider's migrations                  | `migrations`            |

## `protean db upgrade`

Applies the migrations in `versions/` to the database, up to the revision given. The revision defaults to `head`, the latest migration.

```
# Apply every migration
protean db upgrade --domain=my_domain

# Apply the next migration only
protean db upgrade +1 --domain=my_domain

# Print the SQL of every migration, without connecting to the database
protean db upgrade base:head --sql --domain=my_domain
```

With `--sql`, the command prints the SQL and does not connect to the database, so it works while the database is unreachable. A range such as `base:head` names where the SQL starts and ends.

On SQLite, a batch block that copies the table needs `copy_from=` to print its SQL. A block that only creates or drops indexes, or adds plain columns, makes no copy. Most other changes copy the table. The guide says which added columns are plain. See [Print the SQL and run it by hand](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#print-the-sql-and-run-it-by-hand).

**Options**

| Option        | Description                                 | Default                 |
| ------------- | ------------------------------------------- | ----------------------- |
| `--domain`    | Domain module path                          | `.` (current directory) |
| `--directory` | Folder that holds the provider's migrations | `migrations`            |
| `--sql`       | Print the SQL instead of running it         | `False`                 |

## `protean db downgrade`

Reverts migrations in the database, down to the revision given. The revision has no default. Name it, for example `-1` for the last migration, a revision id, or `base` to revert every migration.

```
# Revert the last migration
protean db downgrade -1 --domain=my_domain

# Print the SQL that reverts every migration, without connecting
protean db downgrade head:base --sql --domain=my_domain
```

With `--sql`, the revision must be a range such as `head:base`, because the command does not read the database to learn where it is. Without a range, the command stops with Alembic's message: `downgrade with --sql requires <fromrev>:<torev>`.

On SQLite, the downgrade of a migration that added a column drops that column. Its batch block in `downgrade()` then needs `copy_from=` to print its SQL, even when the upgrade needs none. The other changes that need `copy_from=` are the same as for an upgrade. See [Print the SQL and run it by hand](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/#print-the-sql-and-run-it-by-hand).

Without a revision, the command takes the first word it does not know as the revision. This lets `-1` through. The command also takes a mistyped option, such as `--sqll`, as the revision. Alembic then reports an unknown revision. When a revision is also given, as in `downgrade --sqll head:base`, the command stops with an "unexpected extra argument" error and exits 2.

**Options**

| Option        | Description                                 | Default                 |
| ------------- | ------------------------------------------- | ----------------------- |
| `--domain`    | Domain module path                          | `.` (current directory) |
| `--directory` | Folder that holds the provider's migrations | `migrations`            |
| `--sql`       | Print the SQL instead of running it         | `False`                 |

The three commands read the provider's name from the `protean_provider` option in `alembic.ini`, and make the same checks on the provider as `protean db init`. They stop with a message when the folder has no `alembic.ini`. For a second provider's folder, pass `--directory`:

```
protean db upgrade --directory=migrations/analytics
```

## `protean db check`

Compares the provider's database with the table definitions the domain declares, and prints one line for each difference. It makes the same comparison as `protean db migrate`. It writes no migration file, adds no row to `alembic_version` and changes no table. Like `protean db migrate`, `upgrade` and `downgrade`, it reads the provider's name from the `protean_provider` option in `alembic.ini`.

```
protean db check --domain=my_domain
```

Each line names the operation a migration would need, then the table, then the column, index or constraint where there is one:

```
add_column order.discount
remove_column order.legacy_code
modify_type order.total
add_index order.ix_order_status
add_constraint order.sku
```

The operation says what differs:

- `add_table`, `add_column`, `add_index` and `add_constraint` name what the domain declares and the database lacks.
- `remove_column`, `remove_index` and `remove_constraint` name what a declared table has in the database and the domain does not declare.
- `modify_type`, `modify_nullable` and `modify_comment` name a column whose type, nullability or comment differs.
- `add_fk` and `remove_fk` name a foreign key that the domain declares and the database lacks, or that the database has and the domain does not declare.

A constraint with no name is named by its columns, such as `add_constraint order.sku` for a unique field. A table in a schema other than the provider's is named with its schema, such as `add_table reporting.archive`. A table in the database that the domain does not declare is not reported. When the database and the domain agree, the command prints `The database matches the table definitions.`

The command compares a database at the latest migration only. When the database is at another revision, the command stops with a message that says what to do: run `protean db upgrade`, run `protean db upgrade heads` when the folder has more than one latest migration, or fix a database whose revision the folder does not have.

**Exit codes**

| Code | Meaning                                                  |
| ---- | -------------------------------------------------------- |
| `0`  | The database matches the table definitions.              |
| `1`  | The database differs. The differences are on stdout.     |
| `2`  | The command could not compare. The message is on stderr. |

The command exits 2 when the domain does not load, when the provider fails the checks of `protean db init`, when Alembic is not installed, when the folder has no `alembic.ini`, when a file in the folder is broken, when the database cannot be reached, and when the database is not at the latest migration.

On SQLite, a database URI that names a missing file creates an empty file when the domain connects. When the folder holds a migration, the command then exits 2, because the empty database is not at the latest migration.

The command has two uses:

- In CI, run `protean db upgrade` on an empty database and then `protean db check`. Exit 1 means a model change has no migration. Write one with `protean db migrate`.
- Against a production database, `protean db check` finds a column, index or constraint that someone added or removed by hand, or a column whose type they changed. It does not see the changes that `protean db migrate` cannot detect, listed under [`protean db migrate`](#protean-db-migrate), or a changed server default.

**Options**

| Option        | Description                                 | Default                 |
| ------------- | ------------------------------------------- | ----------------------- |
| `--domain`    | Domain module path                          | `.` (current directory) |
| `--directory` | Folder that holds the provider's migrations | `migrations`            |

## Domain Discovery

All `protean db` commands use the same domain discovery mechanism as `protean server`. The `--domain` option accepts:

- A Python module path: `my_package.domain`
- A file path: `src/my_domain.py`
- A module with instance name: `my_domain:custom_domain`
- `.` (default): Searches the current directory

See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.

## Examples

### Initial Setup

```
# Create all tables for a new project
protean db setup --domain=my_package.domain
```

### Reset Data During Development

```
# Delete all data without dropping schema
protean db truncate --domain=my_package.domain --yes
```

### Migrate to Stream Subscriptions

```
# Turn on the outbox and stream subscriptions in domain.toml:
# [outbox]
# enabled = true
#
# [server]
# default_subscription_type = "stream"

# Create the outbox table, along with any other missing table
protean db setup --domain=my_package.domain
```

On a database under migrations, run `protean db migrate` and then `protean db upgrade` in place of `protean db setup`.

### Full Reset

```
# Drop everything and start fresh
protean db drop --domain=my_package.domain --yes
protean db setup --domain=my_package.domain
```

On a database under migrations, run `protean db downgrade base` and then `protean db upgrade`.
