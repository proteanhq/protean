# Chapter 8: Connecting a Real Database

We switch Bookshelf from in-memory storage to PostgreSQL with a configuration file, then declare two indexes and create the tables. The domain logic stays the same.

## Installing the PostgreSQL Adapter

The PostgreSQL adapter comes with the `postgresql` extra:

```
pip install "protean[shell,postgresql]"
```

## Creating the Configuration File

Create a `domain.toml` file in your project directory:

```
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "postgresql://postgres:postgres@localhost:5432/bookshelf"
```

The domain logic stays the same. Every aggregate, command, event, and projection we have built persists to PostgreSQL instead of memory once the tables exist.

## Starting PostgreSQL

Start a PostgreSQL instance with Docker:

```
docker run -d --name bookshelf-db \
  -e POSTGRES_DB=bookshelf \
  -e POSTGRES_PASSWORD=postgres \
  -p 5432:5432 \
  postgres:15
```

## Indexing for Performance

In a real database, queries that are not identifier lookups need indexes to stay fast. The catalog is browsed by `author` and looked up by `isbn`, so declare indexes for those fields in the class header of `Book`. The fields stay as they are:

```
# fragment
from protean import Index

type BookId = str


class Book(
    Aggregate,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    book_id: BookId = auto(identifier=True)
```

`protean db setup` creates these indexes alongside the table. The same declaration works unchanged on every SQL backend. The in-memory provider you used in earlier chapters has no indexes to create, but it still rejects a second book with the same `isbn`. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) for composite, descending, and partial indexes.

## Creating the Tables

Protean does not create tables when the application starts. Create them with the `protean db setup` command:

```
$ protean db setup --domain bookshelf
Database tables created successfully.
```

## Running the Application

Run the chapter 7 code:

```
$ python bookshelf.py
```

The output is the same as in chapter 7, but now the data is stored in PostgreSQL. Each run adds the same three books, and the unique index on `isbn` rejects them on a second run. Run `protean db truncate --domain bookshelf --yes` before you run the script again.

## Managing the Database Schema

Protean provides CLI commands to manage your database schema:

```
# Create all tables (aggregates, entities, projections)
$ protean db setup --domain bookshelf

# Delete all data but keep the schema intact
$ protean db truncate --domain bookshelf
```

In production, run `protean db setup` as part of your deployment process.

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
- **Indexes** on `author` and `isbn`, which `protean db setup` creates with the table.
- **The same domain logic** running against a different database adapter.
- **`protean db setup` and `protean db truncate`**: CLI commands for schema management.

Our domain logic is now decoupled from storage. In the next chapter, we will organize the growing codebase into a proper project structure.

## Next

[Chapter 9: Structuring the Project →](https://docs.proteanhq.com/dev/tutorials/bookshelf/09-project-structure/index.md)
