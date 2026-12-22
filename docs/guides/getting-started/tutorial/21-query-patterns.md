# Chapter 21: Advanced Query Patterns

The storefront needs rich browsing capabilities: filter books by author,
sort by price, paginate results, and show inventory availability
alongside book information. Now we explore the full range of
`domain.view_for()` and build a cross-aggregate projection.

## ReadOnlyQuerySet in detail

`domain.view_for()` returns a `ReadView`. Its `query` property gives
you a `ReadOnlyQuerySet`. The examples below query the `StorefrontView`
projection that we build later in this chapter. Each one is a small function.
The first one gets the view with `domain.view_for(StorefrontView)`, and the
rest take that view as `catalog`. To try them, put them in a new module,
`bookshelf/queries.py`. The `ReadOnlyQuerySet` supports:

### Filtering

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:filtering"
```

### Excluding

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:excluding"
```

### Ordering

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:ordering"
```

### Pagination

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:pagination"
```

### Chaining

All methods can be chained:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:chaining"
```

### Read-Only Enforcement

`ReadOnlyQuerySet` blocks all mutation operations. Both calls below raise
`NotSupportedError`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:read_only"
```

This enforces the CQRS principle: read models are read-only. You change data by
sending commands to the write side.

## Cross-Aggregate Projections

The storefront needs a unified view showing books *with their stock
levels*, data from two aggregates (Book and Inventory).

### The StorefrontView Projection

Add the projection to `bookshelf/projections.py`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:projection"
```

### The StorefrontProjector

The projector goes in `bookshelf/projections.py` too. The `BookAdded` event
in `bookshelf/events.py` names the price field `price_amount`, so read
`event.price_amount` in place of `event.price` in `on_book_added`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:projector"
```

The projector subscribes to events from *both* Book and Inventory
aggregates. It maintains a single denormalized view that the storefront
can query directly.

## Enhanced API Endpoints

Add a storefront endpoint to `bookshelf/api.py`. The snippet leaves the
`@app.get("/storefront")` decorator commented out so the tests can call the
function directly. Remove the `#` in your module:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch21/domain.py:api_endpoints"
```

Now the storefront can browse with filtering, sorting, and pagination:

```shell
# Browse all books in stock
$ curl "http://localhost:8000/storefront?in_stock=true"

# Search by author, sorted by price
$ curl "http://localhost:8000/storefront?author=Orwell&sort=-price"

# Paginate results
$ curl "http://localhost:8000/storefront?limit=10&offset=20"
```

## What We Built

- A deep understanding of **`ReadOnlyQuerySet`**, filtering, sorting, pagination, and
  read-only enforcement.
- A **`StorefrontView`** cross-aggregate projection combining Book and
  Inventory data.
- **Enhanced API endpoints** with query parameters for rich browsing.

In the final chapter, we will step back and look at the complete
architecture.

## Full Source

??? example "bookshelf.py after chapter 21"

    ```python
    --8<-- "guides/getting-started/tutorial/ch21/domain.py:full"
    ```

## Next

[Chapter 22: The Full Picture →](22-full-picture.md)
