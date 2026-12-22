# Chapter 8: Connecting a Real Database

We switch Bookshelf from in-memory storage to PostgreSQL, with only a configuration change. Our domain code stays exactly the same.

## Installing the PostgreSQL Adapter

The PostgreSQL adapter comes with the `postgresql` extra:

```
pip install "protean[shell,postgresql]"
```

## Creating the Configuration File

Create a `domain.toml` file in your project directory:

```
debug = true
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "postgresql://postgres:postgres@localhost:5432/bookshelf"
```

Adding `domain.toml` is the only change needed. Every aggregate, command, event, and projection we have built will now persist to PostgreSQL instead of memory.

## Starting PostgreSQL

Start a PostgreSQL instance with Docker:

```
docker run -d --name bookshelf-db \
  -e POSTGRES_DB=bookshelf \
  -e POSTGRES_PASSWORD=postgres \
  -p 5432:5432 \
  postgres:15
```

## Running the Application

Run the same code we have been running throughout the tutorial:

```
$ python bookshelf.py
```

The output should look the same as before, but now the data is stored in PostgreSQL. Protean creates the necessary tables automatically on first run.

## Managing the Database Schema

Protean provides CLI commands to manage your database schema explicitly. These are essential for production deployments where you want full control over when tables are created or dropped:

```
# Create all tables (aggregates, entities, projections)
$ protean db setup --domain bookshelf

# Drop all tables (use with care!)
$ protean db drop --domain bookshelf

# Delete all data but keep the schema intact
$ protean db truncate --domain bookshelf
```

In development, Protean creates tables automatically. In production, use `protean db setup` as part of your deployment process.

## Indexing for Performance

Now that the data is stored in a real database, queries that aren't simple identifier lookups need indexes to stay fast. The catalog is browsed by `category` and looked up by `isbn`, so declare indexes for those paths on the `Book` aggregate:

```
# fragment
from protean import Index


class Book(
    Aggregate,
    indexes=[
        Index("isbn", unique=True),
        Index("category"),
    ],
):
    isbn: String(max_length=20, required=True)
    title: String(max_length=255, required=True)
    category: String(max_length=64)
```

`protean db setup` creates these indexes alongside the table. The same declaration works unchanged on every SQL backend. The in-memory provider you used in earlier chapters has no indexes to create, but it still rejects a second book with the same `isbn`. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) for composite, descending, and partial indexes.

## Verifying Persistence

To confirm data is in the database, use the Protean shell:

```
$ protean shell --domain bookshelf
>>> repo = domain.repository_for(Book)
>>> books = repo.query.all()
>>> books.total
3
```

Or connect to PostgreSQL directly:

```
docker exec -it bookshelf-db psql -U postgres -d bookshelf -c "SELECT title FROM book;"
```

Production Credentials

For production, use environment variables instead of hardcoded credentials: `database_uri = "${DATABASE_URL}"`. See [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md) for details on environment variables, multiple databases, and per-environment settings.

## What We Built

- A **`domain.toml`** configuration file that switches the database from memory to PostgreSQL.
- **Zero code changes**: The same domain logic runs against any database adapter.
- **`protean db setup/drop/truncate`**: CLI commands for schema management.

Our domain logic is now decoupled from storage. In the next chapter, we will organize the growing codebase into a proper project structure.

## Next

[Chapter 9: Structuring the Project →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/09-project-structure/index.md)
