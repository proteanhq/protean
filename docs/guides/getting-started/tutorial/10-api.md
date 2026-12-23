# Chapter 10: Exposing the Domain Through an API

Our domain logic works and the project is organized, but nobody can use the
bookstore yet. Now we build a FastAPI web layer that translates HTTP requests
into domain commands and projection queries.

!!! note "Thin Endpoints"
    API endpoints are **thin adapters** at the boundary of the domain.
    They translate HTTP requests into commands, hand them to
    `domain.process()`, and translate the results back to HTTP responses.
    All business logic stays in the domain layer.

## Setting Up FastAPI

The `server` extra installs FastAPI and Uvicorn:

```shell
pip install "protean[shell,postgresql,server]"
```

Create `bookshelf/api.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/api.py:app_setup"
```

FastAPI runs `lifespan` once for each server process. The code before `yield`
initializes the domain when Uvicorn starts the app, and `domain.close()` releases
its connections when Uvicorn stops. `protean server` (Chapter 12) imports every
module of the package and calls `init()` itself, so `api.py` makes no `init()`
call at import.

`DomainContextMiddleware` ensures every request runs inside the correct
domain context. `register_exception_handlers()` maps domain exceptions
(like `ObjectNotFoundError`, `ValidationError`) to standard HTTP error
responses (404, 400, etc.).

## Write Endpoints: Commands

Each write endpoint translates an HTTP request into a command and
dispatches it:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/api.py:write_endpoints"
```

Each endpoint that creates an aggregate follows the same steps:

1. Accept a Pydantic request model.
2. Generate the id of the new aggregate with `uuid4()`.
3. Build a domain command from the request data and the id.
4. Call `domain.process(command)`.
5. Return the id.

`AddBook` declares `book_id` as its identifier field, and `PlaceOrder`
declares `order_id`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/commands.py:add_book"
```

The command handlers create the `Book` and the `Order` with the id the command
carries, so the endpoint returns the id it generated. When commands run in the
background (Chapter 12), `domain.process()` returns the command's position in
the event store or `None`, and the endpoint still returns the id of the new
aggregate.

## Read Endpoints: Querying Projections

Read endpoints query projections using `domain.view_for()`, which returns a
`ReadView`. The read-side entry point for projections:

```python
# fragment
--8<-- "guides/getting-started/tutorial/bookshelf/api.py:read_endpoints"
```

`domain.view_for(BookCatalog)` returns a `ReadView` with `get()` for
single-record lookups, `query` for a `ReadOnlyQuerySet` (filtering,
sorting, pagination), `find_by()`, `count()`, and `exists()`. All
mutation operations are blocked.

## Running the API

Start the server:

```shell
$ uvicorn bookshelf.api:app --reload
INFO:     Uvicorn running on http://127.0.0.1:8000
```

Test it with `curl`:

```shell
# Add a book
$ curl -X POST http://localhost:8000/books \
  -H "Content-Type: application/json" \
  -d '{"title": "The Great Gatsby", "author": "F. Scott Fitzgerald", "price_amount": 12.99}'

{"book_id": "a3b2c1d0-..."}

# Browse the catalog
$ curl http://localhost:8000/catalog

{"entries": [{"book_id": "a3b2c1d0-...", "title": "The Great Gatsby", ...}], "total": 1}

# Place an order
$ curl -X POST http://localhost:8000/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_name": "Alice", "book_title": "The Great Gatsby", "quantity": 1, "unit_price_amount": 12.99}'

{"order_id": "e5f6g7h8-..."}
```

Visit `http://localhost:8000/docs` for the interactive Swagger
documentation that FastAPI generates automatically.

## What We Built

- A **FastAPI application** with `DomainContextMiddleware` and automatic
  error handling.
- **Write endpoints** that translate HTTP requests into domain commands.
- **Read endpoints** that query projections with `domain.view_for()`.
- A running **web server** that exposes the bookstore over HTTP.

In the next chapter, we will add tests for everything we have built so
far, domain logic, command flows, and API endpoints.

## Full Source

??? example "bookshelf/api.py after chapter 10"

    ```python
    --8<-- "guides/getting-started/tutorial/bookshelf/api.py:full"
    ```

## Next

[Chapter 11: Testing Your Domain →](11-testing.md)
