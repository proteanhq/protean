# Chapter 21: Advanced Query Patterns

The storefront needs rich browsing capabilities: filter books by author, sort by price, paginate results, and show inventory availability alongside book information. Now we explore the full range of `domain.view_for()` and build a cross-aggregate projection.

## ReadOnlyQuerySet in detail

`domain.view_for()` returns a `ReadView`. Its `query` property gives you a `ReadOnlyQuerySet`. The examples below query the `StorefrontView` projection that we build later in this chapter. Each one is a small function. The first one gets the view with `domain.view_for(StorefrontView)`, and the rest take that view as `catalog`. To try them, put them in a new module, `bookshelf/queries.py`. The `ReadOnlyQuerySet` supports:

### Filtering

```
# fragment
def filter_books() -> tuple[ResultSet, ResultSet]:
    catalog = domain.view_for(StorefrontView)

    # Exact match
    by_orwell = catalog.query.filter(author="George Orwell").all()

    # Multiple conditions (AND)
    cheap_orwell = catalog.query.filter(
        author="George Orwell",
        price__lte=15.00,
    ).all()
    return by_orwell, cheap_orwell
```

### Excluding

```
# fragment
def exclude_unknown(catalog: ReadView) -> ResultSet:
    # Exclude specific values
    return catalog.query.exclude(author="Unknown").all()
```

### Ordering

```
# fragment
def order_books(catalog: ReadView) -> tuple[ResultSet, ResultSet, ResultSet]:
    # Ascending
    cheapest_first = catalog.query.order_by("price").all()

    # Descending (prefix with -)
    dearest_first = catalog.query.order_by("-price").all()

    # Multiple fields
    by_author = catalog.query.order_by(["author", "-price"]).all()
    return cheapest_first, dearest_first, by_author
```

### Pagination

```
# fragment
def paginate(catalog: ReadView) -> tuple[ResultSet, ResultSet]:
    # First page (10 items)
    page1 = catalog.query.limit(10).offset(0).all()
    print(page1.page)  # 1
    print(page1.page_size)  # 10 (alias for limit)
    print(page1.total_pages)  # total pages based on matching records
    print(page1.has_next)  # True if more pages exist

    # Second page
    page2 = catalog.query.limit(10).offset(10).all()
    print(page2.page)  # 2
    print(page2.has_prev)  # True
    return page1, page2
```

### Chaining

All methods can be chained:

```
# fragment
def cheapest_orwell_books(catalog: ReadView) -> ResultSet:
    return (
        catalog.query.filter(author="George Orwell")
        .exclude(price__gt=20.00)
        .order_by("-price")
        .limit(10)
        .all()
    )
```

### Read-Only Enforcement

`ReadOnlyQuerySet` blocks all mutation operations. Both calls below raise `NotSupportedError`:

```
# fragment
from protean.exceptions import NotSupportedError


def try_to_write(catalog: ReadView) -> list[str]:
    blocked = []
    try:
        catalog.query.update(price=0)
    except NotSupportedError:
        blocked.append("update")
    try:
        catalog.query.delete()
    except NotSupportedError:
        blocked.append("delete")
    return blocked
```

This enforces the CQRS principle: read models are read-only. You change data by sending commands to the write side.

## Cross-Aggregate Projections

The storefront needs a unified view showing books *with their stock levels*, data from two aggregates (Book and Inventory).

### The StorefrontView Projection

Add the projection to `bookshelf/projections.py`:

```
# fragment
class StorefrontView(Projection):
    """Cross-aggregate projection combining Book and Inventory data."""

    book_id: Identifier(identifier=True, required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price: Float()
    quantity: Integer(default=0)
    in_stock: Boolean(default=False)
```

### The StorefrontProjector

The projector goes in `bookshelf/projections.py` too. The `BookAdded` event in `bookshelf/events.py` names the price field `price_amount`, so read `event.price_amount` in place of `event.price` in `on_book_added`:

```
# fragment
class StorefrontProjector(
    Projector,
    projector_for=StorefrontView,
    aggregates=[Book, Inventory],
):
    """Maintains the StorefrontView from Book and Inventory events."""

    @on(BookAdded)
    def on_book_added(self, event: BookAdded):
        entry = StorefrontView(
            book_id=event.book_id,
            title=event.title,
            author=event.author,
            price=event.price,
            quantity=0,
            in_stock=False,
        )
        current_domain.repository_for(StorefrontView).add(entry)

    @on(InventoryStocked)
    def on_inventory_stocked(self, event: InventoryStocked):
        repo = current_domain.repository_for(StorefrontView)
        try:
            entry = repo.get(event.book_id)
            entry.quantity = event.quantity
            entry.in_stock = event.quantity > 0
            repo.add(entry)
        except Exception:
            pass  # Book not yet in storefront
```

The projector subscribes to events from *both* Book and Inventory aggregates. It maintains a single denormalized view that the storefront can query directly.

## Enhanced API Endpoints

Add a storefront endpoint to `bookshelf/api.py`. The snippet leaves the `@app.get("/storefront")` decorator commented out so the tests can call the function directly. Remove the `#` in your module:

```
# fragment
# bookshelf/api.py: enhanced storefront endpoint


# @app.get("/storefront")
def browse_storefront(
    author: str | None = None,
    in_stock: bool | None = None,
    sort: str = "title",
    limit: int = 20,
    offset: int = 0,
):
    qs = domain.view_for(StorefrontView).query

    if author:
        qs = qs.filter(author=author)
    if in_stock is not None:
        qs = qs.filter(in_stock=in_stock)

    qs = qs.order_by(sort).limit(limit).offset(offset)
    results = qs.all()

    return {
        "entries": [
            {
                "book_id": str(e.book_id),
                "title": e.title,
                "author": e.author,
                "price": e.price,
                "quantity": e.quantity,
                "in_stock": e.in_stock,
            }
            for e in results.items
        ],
        "total": results.total,
        "page": results.page,
        "page_size": results.page_size,
        "total_pages": results.total_pages,
    }
```

Now the storefront can browse with filtering, sorting, and pagination:

```
# Browse all books in stock
$ curl "http://localhost:8000/storefront?in_stock=true"

# Search by author, sorted by price
$ curl "http://localhost:8000/storefront?author=Orwell&sort=-price"

# Paginate results
$ curl "http://localhost:8000/storefront?limit=10&offset=20"
```

## What We Built

- A deep understanding of **`ReadOnlyQuerySet`**, filtering, sorting, pagination, and read-only enforcement.
- A **`StorefrontView`** cross-aggregate projection combining Book and Inventory data.
- **Enhanced API endpoints** with query parameters for rich browsing.

In the final chapter, we will step back and look at the complete architecture.

## Full Source

bookshelf.py after chapter 21

```
from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.core.queryset import ResultSet
from protean.core.view import ReadView
from protean.fields import Boolean, Float, Identifier, Integer, String
from protean.utils.globals import current_domain

domain = Domain(name="bookshelf")
domain.config["event_processing"] = "sync"


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price: Float(default=0.0)


class Inventory(Aggregate):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    quantity: Integer(default=0)


class BookAdded(Event, part_of=Book):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price: Float()


class InventoryStocked(Event, part_of=Inventory):
    book_id: Identifier(required=True)
    title: String(max_length=200)
    quantity: Integer()


class StorefrontView(Projection):
    """Cross-aggregate projection combining Book and Inventory data."""

    book_id: Identifier(identifier=True, required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price: Float()
    quantity: Integer(default=0)
    in_stock: Boolean(default=False)




class StorefrontProjector(
    Projector,
    projector_for=StorefrontView,
    aggregates=[Book, Inventory],
):
    """Maintains the StorefrontView from Book and Inventory events."""

    @on(BookAdded)
    def on_book_added(self, event: BookAdded):
        entry = StorefrontView(
            book_id=event.book_id,
            title=event.title,
            author=event.author,
            price=event.price,
            quantity=0,
            in_stock=False,
        )
        current_domain.repository_for(StorefrontView).add(entry)

    @on(InventoryStocked)
    def on_inventory_stocked(self, event: InventoryStocked):
        repo = current_domain.repository_for(StorefrontView)
        try:
            entry = repo.get(event.book_id)
            entry.quantity = event.quantity
            entry.in_stock = event.quantity > 0
            repo.add(entry)
        except Exception:
            pass  # Book not yet in storefront




domain.init()


def filter_books() -> tuple[ResultSet, ResultSet]:
    catalog = domain.view_for(StorefrontView)

    # Exact match
    by_orwell = catalog.query.filter(author="George Orwell").all()

    # Multiple conditions (AND)
    cheap_orwell = catalog.query.filter(
        author="George Orwell",
        price__lte=15.00,
    ).all()
    return by_orwell, cheap_orwell


def exclude_unknown(catalog: ReadView) -> ResultSet:
    # Exclude specific values
    return catalog.query.exclude(author="Unknown").all()


def order_books(catalog: ReadView) -> tuple[ResultSet, ResultSet, ResultSet]:
    # Ascending
    cheapest_first = catalog.query.order_by("price").all()

    # Descending (prefix with -)
    dearest_first = catalog.query.order_by("-price").all()

    # Multiple fields
    by_author = catalog.query.order_by(["author", "-price"]).all()
    return cheapest_first, dearest_first, by_author


def paginate(catalog: ReadView) -> tuple[ResultSet, ResultSet]:
    # First page (10 items)
    page1 = catalog.query.limit(10).offset(0).all()
    print(page1.page)  # 1
    print(page1.page_size)  # 10 (alias for limit)
    print(page1.total_pages)  # total pages based on matching records
    print(page1.has_next)  # True if more pages exist

    # Second page
    page2 = catalog.query.limit(10).offset(10).all()
    print(page2.page)  # 2
    print(page2.has_prev)  # True
    return page1, page2


def cheapest_orwell_books(catalog: ReadView) -> ResultSet:
    return (
        catalog.query.filter(author="George Orwell")
        .exclude(price__gt=20.00)
        .order_by("-price")
        .limit(10)
        .all()
    )


from protean.exceptions import NotSupportedError


def try_to_write(catalog: ReadView) -> list[str]:
    blocked = []
    try:
        catalog.query.update(price=0)
    except NotSupportedError:
        blocked.append("update")
    try:
        catalog.query.delete()
    except NotSupportedError:
        blocked.append("delete")
    return blocked




# bookshelf/api.py: enhanced storefront endpoint


# @app.get("/storefront")
def browse_storefront(
    author: str | None = None,
    in_stock: bool | None = None,
    sort: str = "title",
    limit: int = 20,
    offset: int = 0,
):
    qs = domain.view_for(StorefrontView).query

    if author:
        qs = qs.filter(author=author)
    if in_stock is not None:
        qs = qs.filter(in_stock=in_stock)

    qs = qs.order_by(sort).limit(limit).offset(offset)
    results = qs.all()

    return {
        "entries": [
            {
                "book_id": str(e.book_id),
                "title": e.title,
                "author": e.author,
                "price": e.price,
                "quantity": e.quantity,
                "in_stock": e.in_stock,
            }
            for e in results.items
        ],
        "total": results.total,
        "page": results.page,
        "page_size": results.page_size,
        "total_pages": results.total_pages,
    }
```

## Next

[Chapter 22: The Full Picture →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/22-full-picture/index.md)
