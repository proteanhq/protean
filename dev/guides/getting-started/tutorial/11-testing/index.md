# Chapter 11: Testing Your Domain

We set up pytest for Bookshelf and write tests that verify our business logic, commands, events, invariants, projections, and API endpoints.

Focus on business logic

Protean validates fields, enforces immutability, and wires domain elements together automatically. Your tests should focus on the behavior *you* wrote: invariants, state transitions, command flows, and event reactions. For a deeper discussion, see [Testing](https://docs.proteanhq.com/dev/guides/testing/index.md).

## Setting Up Tests

Install pytest, and httpx, which FastAPI's `TestClient` needs:

```
pip install pytest httpx
```

Protean ships with a pytest plugin and `DomainFixture` that handles initialization, context management, and cleanup. Create a `conftest.py`:

```
import pytest

from protean.integrations.pytest import DomainFixture


@pytest.fixture(scope="session")
def app_fixture():
    # pytest loads this file before the Protean plugin sets PROTEAN_ENV, so the
    # domain is imported here, after the plugin has run.
    from bookshelf import domain  # noqa: PLC0415

    domain.config["event_processing"] = "sync"
    domain.config["command_processing"] = "sync"

    fixture = DomainFixture(domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(autouse=True)
def _ctx(app_fixture):
    with app_fixture.domain_context():
        yield
```

`DomainFixture.setup()` calls `domain.init()` to discover and wire all domain elements, and creates database schema if needed. The `_ctx` fixture activates the domain context for each test and resets all data on exit. Inside your tests, use `current_domain` to access the active domain.

## Testing Aggregates and Invariants

Test the business rules *you* wrote, invariants, state guards, and meaningful state transitions:

```
import pytest
from bookshelf.models import Money, Order, OrderItem

from protean.exceptions import ValidationError


def test_order_must_have_items():
    with pytest.raises(ValidationError) as exc:
        Order(customer_name="Alice")
    assert "at least one item" in str(exc.value.messages)


def test_cannot_modify_shipped_order():
    order = Order(
        customer_name="Alice",
        items=[
            OrderItem(book_title="Gatsby", quantity=1, unit_price=Money(amount=12.99))
        ],
    )
    order.ship()

    with pytest.raises(ValidationError) as exc:
        order.add_item("Another Book", 1, Money(amount=9.99))
    assert "shipped" in str(exc.value.messages)
```

### Testing Value Objects

Value object tests should focus on domain behavior, equality semantics and any custom logic:

```
from bookshelf.models import Money


def test_money_equality():
    m1 = Money(amount=12.99, currency="USD")
    m2 = Money(amount=12.99, currency="USD")
    m3 = Money(amount=14.99, currency="USD")

    assert m1 == m2
    assert m1 != m3
```

## Testing Commands and Handlers

Test the full command processing flow. The `_ctx` fixture ensures `current_domain` is available:

```
from bookshelf.commands import AddBook
from bookshelf.models import Book, Inventory

from protean.utils.globals import current_domain


def test_add_book_command():
    book_id = current_domain.process(
        AddBook(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            price_amount=12.99,
        ),
        asynchronous=False,
    )

    book = current_domain.repository_for(Book).get(book_id)
    assert book.title == "The Great Gatsby"
    assert book.price.amount == 12.99


def test_add_book_raises_event():
    current_domain.process(
        AddBook(
            title="Dune",
            author="Frank Herbert",
            price_amount=15.99,
        ),
        asynchronous=False,
    )

    # With sync processing, the event handler runs immediately
    inventories = current_domain.repository_for(Inventory).query.all()
    assert inventories.total == 1
```

## Testing Events and Event Handlers

Verify that events trigger the expected reactions:

```
from bookshelf.models import Book, Inventory, Money

from protean.utils.globals import current_domain


def test_book_added_creates_inventory():
    """When a book is added, an inventory record should be created."""
    book = Book(
        title="1984",
        author="George Orwell",
        price=Money(amount=11.99),
    )
    book.add_to_catalog()
    current_domain.repository_for(Book).add(book)

    inventories = current_domain.repository_for(Inventory).query.all()
    assert inventories.total == 1
    assert inventories.items[0].title == "1984"
```

## Testing Projections

Verify that projectors maintain projections correctly using `domain.view_for()`:

```
from bookshelf.models import Book, Money
from bookshelf.projections import BookCatalog

from protean.utils.globals import current_domain


def test_book_catalog_projection():
    """Adding a book should create a catalog entry."""
    book = Book(
        title="Dune",
        author="Frank Herbert",
        price=Money(amount=15.99),
    )
    book.add_to_catalog()
    current_domain.repository_for(Book).add(book)

    entries = current_domain.view_for(BookCatalog).query.all()
    assert entries.total == 1
    assert entries.items[0].title == "Dune"
```

## Testing API Endpoints

Test the FastAPI endpoints using `TestClient`:

```
from bookshelf.api import app
from bookshelf.models import Book
from fastapi.testclient import TestClient

from protean.utils.globals import current_domain

client = TestClient(app)


def test_add_book_endpoint():
    response = client.post(
        "/books",
        json={
            "title": "The Great Gatsby",
            "author": "F. Scott Fitzgerald",
            "price_amount": 12.99,
        },
    )
    assert response.status_code == 200

    book = current_domain.repository_for(Book).get(response.json()["book_id"])
    assert book.title == "The Great Gatsby"


def test_browse_catalog():
    # Add a book first
    client.post(
        "/books",
        json={
            "title": "Dune",
            "author": "Frank Herbert",
            "price_amount": 15.99,
        },
    )

    response = client.get("/catalog")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] >= 1


def test_book_not_found():
    response = client.get("/catalog/nonexistent-id")
    assert response.status_code == 404
```

## Integration Testing

Test complete flows from command to final state:

```
from bookshelf.commands import AddBook
from bookshelf.models import Money, Order, OrderItem

from protean.utils.globals import current_domain


def test_full_order_flow():
    """End-to-end: add book -> place order -> verify."""
    current_domain.process(
        AddBook(title="Dune", author="Frank Herbert", price_amount=15.99),
        asynchronous=False,
    )

    order = Order(
        customer_name="Alice",
        items=[
            OrderItem(book_title="Dune", quantity=2, unit_price=Money(amount=15.99))
        ],
    )
    current_domain.repository_for(Order).add(order)

    order.confirm()
    current_domain.repository_for(Order).add(order)

    saved = current_domain.repository_for(Order).get(order.id)
    assert saved.status == "CONFIRMED"
```

## Running Tests

The tests import `bookshelf`, so pytest needs the project folder on the import path. Add this to `pyproject.toml`:

```
[tool.pytest.ini_options]
pythonpath = ["."]
```

Then run the tests from the project folder:

```
$ pytest -v
```

The pytest plugin sets `PROTEAN_ENV` to `test`, so Protean applies the `[test]` section of the `domain.toml` from Chapter 9. The tests use the in-memory database, and PostgreSQL does not need to run. For testing against real infrastructure, see the [Testing guide](https://docs.proteanhq.com/dev/guides/testing/index.md) and the [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md) pattern.

## What We Built

- **Test fixtures** with `DomainFixture` for automatic setup and teardown.
- **Invariant tests** for business rules and state guards.
- **Command flow tests** from dispatch to persisted state.
- **Event handler tests** verifying automatic side effects.
- **Projection tests** confirming projector output using `domain.view_for()`.
- **API endpoint tests** using FastAPI's `TestClient`.
- An **integration test** covering a complete end-to-end flow.

That completes Part II. We have a fully tested bookstore with a web API, a real database, and organized code. In the next chapter, we will move to asynchronous processing so the system can handle real production traffic.

## Next

[Chapter 12: Going Async with the Server →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/12-going-async/index.md)
