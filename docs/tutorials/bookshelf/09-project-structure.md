# Chapter 9: Structuring the Project

Our `bookshelf.py` file has grown to hundreds of lines, aggregates, value objects,
commands, handlers, events, projections, and projectors all in one file. Before
we add an API layer and more features, we need a proper project structure.

## Why Restructure Now?

A single file works for learning, but a real application needs
separation:

- Commands and handlers grow independently of the domain model.
- Projections and projectors change at a different pace than aggregates.
- An API layer needs clean imports from organized modules.
- Tests mirror the source structure.

## The Target Layout

```
bookshelf/
  __init__.py          # Domain instance
  identities.py        # Identity types
  models.py            # Aggregates, entities, value objects
  commands.py          # Commands
  events.py            # Domain events
  handlers.py          # Command handlers and event handlers
  projections.py       # Projections and projectors
domain.toml            # Configuration
tests/
  conftest.py
  test_commands.py
  test_invariants.py
```

## Creating the Package

### The Domain Instance

`bookshelf/__init__.py` defines the domain instance:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/__init__.py:domain_init"
```

### Identity Types

The identity types of the aggregates and of `OrderItem` go in
`bookshelf/identities.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/identities.py:identities"
```

`models.py` imports `events.py`, and both import identity types, so the types
have a module of their own.

### Models

Aggregates, entities, and value objects go in `bookshelf/models.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/models.py:models"
```

### Events

Domain events go in `bookshelf/events.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/events.py:events"
```

### Commands

Commands go in `bookshelf/commands.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/commands.py:commands"
```

### Handlers

Command handlers and event handlers go in `bookshelf/handlers.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/handlers.py:handlers"
```

### Projections

Projections and projectors go in `bookshelf/projections.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/projections.py:projections"
```

### Deleting `bookshelf.py`

The package replaces `bookshelf.py`. Delete the file, so the name `bookshelf`
refers only to the package:

```shell
$ rm bookshelf.py
```

## Domain Auto-Discovery

With a package structure, Protean discovers all domain elements
by scanning the package.

`bookshelf/__init__.py` only creates the domain. The process that runs the
application calls `init()` once, when it starts. The `protean` commands call it
for you. In the next chapter, the API calls it in the function that FastAPI runs
at startup, called the lifespan:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/api.py:init_domain"
```

`domain.init()` finds every `Aggregate`, `Command`, `Event` and other element
class declared in any module of the `bookshelf/` package.

## The Configuration File

Keep `domain.toml` in the project root, next to the `bookshelf/` package.
Read the database URL from an environment variable, and add a `[test]`
section:

```toml
event_processing = "sync"
command_processing = "sync"

[databases.default]
provider = "postgresql"
database_uri = "${DATABASE_URL|postgresql://postgres:postgres@localhost:5432/bookshelf}"

[test]
event_processing = "sync"
command_processing = "sync"

[test.databases.default]
provider = "memory"
```

Protean applies the `[test]` section when the `PROTEAN_ENV` environment
variable is `test`. The pytest plugin sets it, so the tests in Chapter 11 use
the in-memory database and leave the PostgreSQL tables untouched.

## Using CLI Tools

With a package structure, Protean CLI tools need to know which package defines
the domain. Pass the `--domain` flag, or set the `PROTEAN_DOMAIN` environment
variable so you don't have to pass `--domain` every time:

```shell
$ export PROTEAN_DOMAIN=bookshelf
$ protean shell --traverse
```

`protean shell` imports only `bookshelf/__init__.py` unless you pass
`--traverse`. With the flag, it imports every module of the package and puts
each domain element in the shell's namespace. The `protean db` commands always
import every module.

## Recreating the Tables

The package stores the `Book` price as a `Money` value object, and declares
`Order`, `OrderItem` and `Inventory`. The chapter 8 `book` table has a single
`price` column, and the other tables do not exist yet. Drop the two chapter 8
tables, then create every table:

```shell
$ docker exec bookshelf-db psql -U postgres -d bookshelf -c "DROP TABLE book, book_catalog;"
DROP TABLE
$ protean db setup --domain bookshelf
Database tables created successfully.
```

## Verifying the Structure

Open the shell:

```shell
$ protean shell --domain bookshelf --traverse
```

Add a book through the `AddBook` command, then load the book and count the
inventory records that the event handler created:

```pycon
>>> book_id = domain.process(
...     AddBook(title="Dune", author="Frank Herbert", price_amount=9.99)
... )
>>> domain.repository_for(Book).get(book_id).title
'Dune'
>>> domain.repository_for(Inventory).query.all().total
1
```

Exit the shell, then delete the test data so Chapter 10 starts with empty
tables:

```shell
$ protean db truncate --domain bookshelf --yes
All table data deleted successfully.
```

## What We Built

- A proper **Python package** with separate modules for identity types,
  models, commands, events, handlers, and projections.
- **Domain auto-discovery**: `domain.init()` scans the package
  automatically.
- **CLI integration** with `--domain` and `PROTEAN_DOMAIN`.
- The same functionality as before, but organized for growth.

In the next chapter, we will add a FastAPI web layer to expose our
domain through HTTP endpoints.

## Next

[Chapter 10: Exposing the Domain Through an API →](10-api.md)
