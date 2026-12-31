# Chapter 15: Fact Events and the Reporting Pipeline

The marketing team wants a reporting dashboard showing current book
information. They don't want to process individual `BookAdded` and
`BookPriceUpdated` events. They want a single event per change containing the
complete, current book state.

## Delta Events vs. Fact Events

So far, our events have been **delta events**. They describe *what changed*:

| Event | Content |
|-------|---------|
| `BookAdded` | `book_id`, `title`, `author`, `price_amount` |
| `BookPriceUpdated` | `book_id`, `new_price` |

A consumer processing `BookPriceUpdated` only knows the new price, not the
title, author, or any other field. To build a complete picture, it must process
every event from the beginning.

**Fact events** solve this. A fact event contains the *complete current
state* of the aggregate after each change:

| Event | Content |
|-------|---------|
| `BookFactEvent` | `book_id`, `title`, `author`, `isbn`, `price`, `description` |

Every time a Book is persisted, Protean automatically generates a fact
event with the full state.

## Enabling Fact Events

Add `fact_events=True` to the `Book` class in `bookshelf/models.py`. The rest
of the class stays as it is:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch15/domain.py:aggregate"
```

Protean now generates a `BookFactEvent` whenever a Book is persisted.

## Building a Report Projection

The marketing dashboard needs a `BookReport` projection populated from
fact events. Add it to `bookshelf/projections.py`, which already imports
`BookId`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch15/domain.py:projection"
```

Create its table:

```shell
$ protean db setup --domain bookshelf
Database tables created successfully.
```

## Consuming Fact Events

Protean writes each fact event to its own event store stream,
`bookshelf::book-fact-<id>`, beside the book's delta events in
`bookshelf::book-<id>`. The server delivers both kinds on the `bookshelf::book`
stream category, so an event handler that is part of `Book` receives delta
events and fact events. The handler below skips the delta events.

Import the projection at the top of `bookshelf/handlers.py`:

```python
# fragment
from bookshelf.projections import BookReport
```

Then add the handler to the same file:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch15/domain.py:handler"
```

The handler receives the complete state and can overwrite the projection. It
does not need to track deltas. `Book` holds its price as a `Money` value object,
so `event.price` is a `Money` too, and the handler stores its `amount` in the
projection's `price` field.

## Verifying

The Full Source below holds only the elements this chapter uses, in one file.
It runs this check when you run it as a script:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch15/domain.py:usage"
```

Every time a book is added or updated, a fact event with the complete current
state is written to the event store. The marketing team never needs to
understand the internal event schema. They just consume fact events.

## What We Built

- **Fact events** with `fact_events=True` on the Book aggregate.
- A **`BookReport`** projection for the marketing dashboard.
- A **`BookReportHandler`** consuming fact events from the event store.
- Understanding of delta vs. fact events and when to use each.

That completes Part III. The bookstore now runs asynchronously, validates
inventory before shipping, integrates with external suppliers, and
feeds a marketing dashboard. In the next chapter, we will coordinate order
fulfillment across several aggregates with a process manager.

## Full Source

??? example "Chapter 15 in one file"

    ```python
    --8<-- "guides/getting-started/tutorial/ch15/domain.py:full"
    ```

## Next

[Chapter 16: Orchestrating Multi-Step Workflows with Process Managers →](16-process-managers.md)
