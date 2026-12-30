# Chapter 10: Exposing the Domain Through an API

Our domain logic works and the project is organized, but nobody can use the bookstore yet. Now we build a FastAPI web layer that translates HTTP requests into domain commands and projection queries.

Thin Endpoints

API endpoints are **thin adapters** at the boundary of the domain. They translate HTTP requests into commands, hand them to `domain.process()`, and translate the results back to HTTP responses. All business logic stays in the domain layer.

## Setting Up FastAPI

The `server` extra installs FastAPI and Uvicorn:

```
pip install "protean[shell,postgresql,server]"
```

Create `bookshelf/api.py`:

```
# fragment
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from pydantic import BaseModel

from bookshelf import domain
from bookshelf.commands import AddBook, ConfirmOrder, PlaceOrder, ShipOrder
from bookshelf.projections import BookCatalog
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    domain.init()  # traverse=True by default: scans bookshelf/ for elements
    try:
        yield
    finally:
        domain.close()



app = FastAPI(title="Bookshelf API", lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
register_exception_handlers(app)
```

FastAPI runs `lifespan` once for each server process. The code before `yield` initializes the domain when Uvicorn starts the app, and `domain.close()` releases its connections when Uvicorn stops. `protean server` (Chapter 12) imports every module of the package and calls `init()` itself, so `api.py` makes no `init()` call at import.

`DomainContextMiddleware` ensures every request runs inside the correct domain context. `register_exception_handlers()` maps domain exceptions (like `ObjectNotFoundError`, `ValidationError`) to standard HTTP error responses (404, 400, etc.).

## Write Endpoints: Commands

Each write endpoint translates an HTTP request into a command and dispatches it:

```
# fragment
class AddBookRequest(BaseModel):
    title: str
    author: str
    isbn: str | None = None
    price_amount: float
    description: str | None = None


class PlaceOrderRequest(BaseModel):
    customer_name: str
    book_title: str
    quantity: int
    unit_price_amount: float


@app.post("/books")
def add_book(request: AddBookRequest):
    book_id = str(uuid4())
    domain.process(
        AddBook(
            book_id=book_id,
            title=request.title,
            author=request.author,
            isbn=request.isbn,
            price_amount=request.price_amount,
            description=request.description,
        )
    )
    return {"book_id": book_id}


@app.post("/orders")
def place_order(request: PlaceOrderRequest):
    order_id = str(uuid4())
    domain.process(
        PlaceOrder(
            order_id=order_id,
            customer_name=request.customer_name,
            book_title=request.book_title,
            quantity=request.quantity,
            unit_price_amount=request.unit_price_amount,
        )
    )
    return {"order_id": order_id}


@app.post("/orders/{order_id}/confirm")
def confirm_order(order_id: str):
    domain.process(ConfirmOrder(order_id=order_id))
    return {"status": "confirmed"}


@app.post("/orders/{order_id}/ship")
def ship_order(order_id: str):
    domain.process(ShipOrder(order_id=order_id))
    return {"status": "shipped"}
```

Each endpoint that creates an aggregate follows the same steps:

1. Accept a Pydantic request model.
1. Generate the id of the new aggregate with `uuid4()`.
1. Build a domain command from the request data and the id.
1. Call `domain.process(command)`.
1. Return the id.

`AddBook` declares `book_id` as its identifier field, and `PlaceOrder` declares `order_id`:

```
# fragment
class AddBook(Command, part_of=Book):
    book_id: str = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    description: str | None = None
```

The command handlers create the `Book` and the `Order` with the id the command carries, so the endpoint returns the id it generated. When commands run in the background (Chapter 12), `domain.process()` returns the command's position in the event store or `None`, and the endpoint still returns the id of the new aggregate.

## Read Endpoints: Querying Projections

Read endpoints query projections using `domain.view_for()`, which returns a `ReadView`. The read-side entry point for projections:

```
# fragment
@app.get("/catalog")
def browse_catalog():
    results = domain.view_for(BookCatalog).query.all()
    return {
        "entries": [
            {
                "book_id": str(entry.book_id),
                "title": entry.title,
                "author": entry.author,
                "price": entry.price,
                "isbn": entry.isbn,
            }
            for entry in results.items
        ],
        "total": results.total,
    }


@app.get("/catalog/{book_id}")
def get_catalog_entry(book_id: str):
    entry = domain.view_for(BookCatalog).get(book_id)
    return {
        "book_id": str(entry.book_id),
        "title": entry.title,
        "author": entry.author,
        "price": entry.price,
        "isbn": entry.isbn,
    }
```

`domain.view_for(BookCatalog)` returns a `ReadView` with `get()` for single-record lookups, `query` for a `ReadOnlyQuerySet` (filtering, sorting, pagination), `find_by()`, `count()`, and `exists()`. All mutation operations are blocked.

## Running the API

Start the server:

```
$ uvicorn bookshelf.api:app --reload
INFO:     Uvicorn running on http://127.0.0.1:8000
```

Test it with `curl`:

```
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

Visit `http://localhost:8000/docs` for the interactive Swagger documentation that FastAPI generates automatically.

## What We Built

- A **FastAPI application** with `DomainContextMiddleware` and automatic error handling.
- **Write endpoints** that translate HTTP requests into domain commands.
- **Read endpoints** that query projections with `domain.view_for()`.
- A running **web server** that exposes the bookstore over HTTP.

In the next chapter, we will add tests for everything we have built so far, domain logic, command flows, and API endpoints.

## Full Source

bookshelf/api.py after chapter 10

```
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI
from pydantic import BaseModel

from bookshelf import domain
from bookshelf.commands import AddBook, ConfirmOrder, PlaceOrder, ShipOrder
from bookshelf.projections import BookCatalog
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    domain.init()  # traverse=True by default: scans bookshelf/ for elements
    try:
        yield
    finally:
        domain.close()



app = FastAPI(title="Bookshelf API", lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
register_exception_handlers(app)


class AddBookRequest(BaseModel):
    title: str
    author: str
    isbn: str | None = None
    price_amount: float
    description: str | None = None


class PlaceOrderRequest(BaseModel):
    customer_name: str
    book_title: str
    quantity: int
    unit_price_amount: float


@app.post("/books")
def add_book(request: AddBookRequest):
    book_id = str(uuid4())
    domain.process(
        AddBook(
            book_id=book_id,
            title=request.title,
            author=request.author,
            isbn=request.isbn,
            price_amount=request.price_amount,
            description=request.description,
        )
    )
    return {"book_id": book_id}


@app.post("/orders")
def place_order(request: PlaceOrderRequest):
    order_id = str(uuid4())
    domain.process(
        PlaceOrder(
            order_id=order_id,
            customer_name=request.customer_name,
            book_title=request.book_title,
            quantity=request.quantity,
            unit_price_amount=request.unit_price_amount,
        )
    )
    return {"order_id": order_id}


@app.post("/orders/{order_id}/confirm")
def confirm_order(order_id: str):
    domain.process(ConfirmOrder(order_id=order_id))
    return {"status": "confirmed"}


@app.post("/orders/{order_id}/ship")
def ship_order(order_id: str):
    domain.process(ShipOrder(order_id=order_id))
    return {"status": "shipped"}




@app.get("/catalog")
def browse_catalog():
    results = domain.view_for(BookCatalog).query.all()
    return {
        "entries": [
            {
                "book_id": str(entry.book_id),
                "title": entry.title,
                "author": entry.author,
                "price": entry.price,
                "isbn": entry.isbn,
            }
            for entry in results.items
        ],
        "total": results.total,
    }


@app.get("/catalog/{book_id}")
def get_catalog_entry(book_id: str):
    entry = domain.view_for(BookCatalog).get(book_id)
    return {
        "book_id": str(entry.book_id),
        "title": entry.title,
        "author": entry.author,
        "price": entry.price,
        "isbn": entry.isbn,
    }
```

## Next

[Chapter 11: Testing Your Domain →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/11-testing/index.md)
