# Chapter 7: Projections and Projectors

We create a `BookCatalog` projection, a read-optimized view that stays in sync
with our Book aggregate through events.

!!! note "CQRS Concept"
    Projections are a **CQRS** pattern. They separate your read model from
    your write model. Without projections, you query aggregates directly
    through repositories. Projections become valuable when your read and
    write needs diverge.

## Why Projections?

Our aggregates enforce business rules, but for listing books in a catalog we
want flat, fast data with no nested value objects and no business logic.
Projections give us that.

## Recording Price Changes

The projection needs an event for each change to a book. The chapter's
`BookAdded` event carries the catalog fields, and a new `BookPriceUpdated`
event records a price change:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch07/domain.py:events"
```

Add an `update_price` method to `Book` that changes the price and raises the
event:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch07/domain.py:update_price"
```

## Defining a Projection

A projection is a flat data structure optimized for queries:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch07/domain.py:projection"
```

Notice that the projection has only simple fields, of types `BookId`, `str` and
`float`. No associations or references. (Value object fields are also allowed in
projections when you need to group related attributes.) The `identifier=True` on
`book_id` marks it as the primary key.

## Building a Projector

A **projector** listens to events and maintains the projection:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch07/domain.py:projector"
```

The projector's class keywords name `projector_for=BookCatalog` (the
projection it maintains) and `aggregates=[Book]` (the aggregates whose
events it listens to). The `@on()` decorator specifies which event
triggers each method.

When a `BookAdded` event fires, `on_book_added` creates a catalog entry.
When `BookPriceUpdated` fires, `on_price_updated` updates the existing
entry.

## Querying the Projection

Projections are queried using `domain.view_for()`, which returns a `ReadView`.
The CQRS read-side API:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch07/domain.py:usage"
```

`domain.view_for(BookCatalog)` returns a `ReadView` with typed
read-only methods: `get()` for a single record, `query` for a
`ReadOnlyQuerySet` (filtering, sorting, pagination), `find_by()` for
criteria-based lookup, `count()`, and `exists()`. All mutation
operations are blocked. This enforces the CQRS principle: projections are
read-only.

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
=== Adding Books ===

=== Book Catalog (Projection) ===
Total entries: 3
  The Great Gatsby by F. Scott Fitzgerald — $12.99
  Brave New World by Aldous Huxley — $14.99
  1984 by George Orwell — $11.99

=== Updating Price ===
Updated: The Great Gatsby — $15.99

All checks passed!
```

We never updated the projection directly. The projector reacted to events and
kept the projection in sync automatically. The catalog always reflects the
latest state of the Book aggregate.

## What We Built

- A **`BookCatalog` projection**: flat, query-optimized data.
- A **`BookCatalogProjector`**: listens to Book events and maintains the
  projection.
- **`domain.view_for()`**: The read-only view API for projections
  (with `get()`, `query`, `find_by()`, `count()`, `exists()`).
- Automatic sync: adding or updating a book immediately updates the
  catalog.

In the next chapter, we will switch from in-memory storage to a real
PostgreSQL database.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 7"

    ```python
    --8<-- "guides/getting-started/tutorial/ch07/domain.py:full"
    ```

## Next

[Chapter 8: Connecting a Real Database →](08-persistence.md)
