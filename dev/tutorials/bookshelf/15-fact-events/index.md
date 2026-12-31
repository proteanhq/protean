# Chapter 15: Fact Events and the Reporting Pipeline

The marketing team wants a reporting dashboard showing current book information. They don't want to process individual `BookAdded` and `BookPriceUpdated` events. They want a single event per change containing the complete, current book state.

## Delta Events vs. Fact Events

So far, our events have been **delta events**. They describe *what changed*:

| Event              | Content                                      |
| ------------------ | -------------------------------------------- |
| `BookAdded`        | `book_id`, `title`, `author`, `price_amount` |
| `BookPriceUpdated` | `book_id`, `new_price`                       |

A consumer processing `BookPriceUpdated` only knows the new price, not the title, author, or any other field. To build a complete picture, it must process every event from the beginning.

**Fact events** solve this. A fact event contains the *complete current state* of the aggregate after each change:

| Event           | Content                                                      |
| --------------- | ------------------------------------------------------------ |
| `BookFactEvent` | `book_id`, `title`, `author`, `isbn`, `price`, `description` |

Every time a Book is persisted, Protean automatically generates a fact event with the full state.

## Enabling Fact Events

Add `fact_events=True` to the `Book` class in `bookshelf/models.py`. The rest of the class stays as it is:

```
# fragment
class Book(
    Aggregate,
    fact_events=True,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None

    def add_to_catalog(self):
        self.raise_(
            BookAdded(
                book_id=self.book_id,
                title=self.title,
                author=self.author,
                price_amount=self.price.amount if self.price else 0,
            )
        )

    def update_price(self, new_price: float):
        self.price = Money(amount=new_price)
        self.raise_(BookPriceUpdated(book_id=self.book_id, new_price=new_price))
```

Protean now generates a `BookFactEvent` whenever a Book is persisted.

## Building a Report Projection

The marketing dashboard needs a `BookReport` projection populated from fact events. Add it to `bookshelf/projections.py`, which already imports `BookId`:

```
# fragment
class BookReport(Projection):
    """Marketing dashboard projection: populated from fact events.

    When running with ``protean server`` (async processing), the
    ``BookReportHandler`` below maintains this projection automatically.
    """

    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price: float | None = None
    isbn: str | None = field(max_length=13, default=None)
```

Create its table:

```
$ protean db setup --domain bookshelf
Database tables created successfully.
```

## Consuming Fact Events

Protean writes each fact event to its own event store stream, `bookshelf::book-fact-<id>`, beside the book's delta events in `bookshelf::book-<id>`. The server delivers both kinds on the `bookshelf::book` stream category, so an event handler that is part of `Book` receives delta events and fact events. The handler below skips the delta events.

Import the projection at the top of `bookshelf/handlers.py`:

```
# fragment
from bookshelf.projections import BookReport
```

Then add the handler to the same file:

```
# fragment
class BookReportHandler(EventHandler, part_of=Book):
    """Consumes fact events to maintain the BookReport projection.

    Each fact event contains the complete current state, so we simply
    overwrite the projection entry: no need to apply deltas.

    With async event processing, ``protean server`` delivers delta events
    and fact events to this handler on the ``<domain>::book`` stream
    category.
    """

    @handle("$any")
    def on_book_fact(self, event):
        # Only process fact events (ignore delta events like BookAdded)
        if not event.__class__.__name__.endswith("FactEvent"):
            return

        repo = current_domain.repository_for(BookReport)
        price = event.price.amount if event.price is not None else None

        report = repo.get_or_none(event.book_id)
        if report is None:
            report = BookReport(
                book_id=event.book_id,
                title=event.title,
                author=event.author,
                price=price,
                isbn=event.isbn or "",  # isbn is optional
            )
        else:
            report.title = event.title
            report.author = event.author
            report.price = price
            report.isbn = event.isbn or ""  # isbn is optional

        repo.add(report)
```

The handler receives the complete state and can overwrite the projection. It does not need to track deltas. `Book` holds its price as a `Money` value object, so `event.price` is a `Money` too, and the handler stores its `amount` in the projection's `price` field.

## Verifying

The Full Source below holds only the elements this chapter uses, in one file. It runs this check when you run it as a script:

```
# fragment
if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    with domain.domain_context():
        book_repo = domain.repository_for(Book)

        # Add a book: triggers both the BookAdded event and a fact event
        print("=== Adding a Book ===")
        gatsby = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=Money(amount=12.99),
        )
        gatsby.add_to_catalog()
        book_repo.add(gatsby)

        # Update price: triggers a new fact event with complete state
        print("\n=== Updating Price ===")
        gatsby.update_price(15.99)
        book_repo.add(gatsby)

        # Read fact events from the event store
        fact_stream = f"{Book.meta_.stream_category}-fact-{gatsby.book_id}"
        fact_messages = list(domain.event_store.read_all(fact_stream))
        print(f"\nFact events in stream: {len(fact_messages)}")
        for msg in fact_messages:
            event = msg.to_domain_object()
            print(f"  Title: {event.title}, Price: ${event.price.amount}")

        assert len(fact_messages) == 2  # One per state change
        last_fact = fact_messages[-1].to_domain_object()
        assert last_fact.price.amount == 15.99
        assert last_fact.title == "The Great Gatsby"

        print("\nAll checks passed!")
```

Every time a book is added or updated, a fact event with the complete current state is written to the event store. The marketing team never needs to understand the internal event schema. They just consume fact events.

## What We Built

- **Fact events** with `fact_events=True` on the Book aggregate.
- A **`BookReport`** projection for the marketing dashboard.
- A **`BookReportHandler`** consuming fact events from the event store.
- Understanding of delta vs. fact events and when to use each.

That completes Part III. The bookstore now runs asynchronously, validates inventory before shipping, integrates with external suppliers, and feeds a marketing dashboard. In the next chapter, we will coordinate order fulfillment across several aggregates with a process manager.

## Full Source

Chapter 15 in one file

```
"""Chapter 15: Fact Events and the Reporting Pipeline

Demonstrates how fact events provide a snapshot of aggregate state after every
change.  Fact events are auto-generated when an aggregate is configured with
``fact_events=True``.  The event store keeps them in a separate
``<aggregate>-fact-<id>`` stream, making them ideal for building projections
that only need the latest state rather than reconstructing it from individual
domain events.
"""

from protean import (
    Aggregate,
    Domain,
    Event,
    EventHandler,
    Index,
    Projection,
    ValueObject,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain()


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


type BookId = str


class BookAdded(Event, part_of="Book"):
    book_id: BookId
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price_amount: float | None = None


class BookPriceUpdated(Event, part_of="Book"):
    book_id: BookId
    new_price: float


class Book(
    Aggregate,
    fact_events=True,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None

    def add_to_catalog(self):
        self.raise_(
            BookAdded(
                book_id=self.book_id,
                title=self.title,
                author=self.author,
                price_amount=self.price.amount if self.price else 0,
            )
        )

    def update_price(self, new_price: float):
        self.price = Money(amount=new_price)
        self.raise_(BookPriceUpdated(book_id=self.book_id, new_price=new_price))




class BookReport(Projection):
    """Marketing dashboard projection: populated from fact events.

    When running with ``protean server`` (async processing), the
    ``BookReportHandler`` below maintains this projection automatically.
    """

    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price: float | None = None
    isbn: str | None = field(max_length=13, default=None)




class BookReportHandler(EventHandler, part_of=Book):
    """Consumes fact events to maintain the BookReport projection.

    Each fact event contains the complete current state, so we simply
    overwrite the projection entry: no need to apply deltas.

    With async event processing, ``protean server`` delivers delta events
    and fact events to this handler on the ``<domain>::book`` stream
    category.
    """

    @handle("$any")
    def on_book_fact(self, event):
        # Only process fact events (ignore delta events like BookAdded)
        if not event.__class__.__name__.endswith("FactEvent"):
            return

        repo = current_domain.repository_for(BookReport)
        price = event.price.amount if event.price is not None else None

        report = repo.get_or_none(event.book_id)
        if report is None:
            report = BookReport(
                book_id=event.book_id,
                title=event.title,
                author=event.author,
                price=price,
                isbn=event.isbn or "",  # isbn is optional
            )
        else:
            report.title = event.title
            report.author = event.author
            report.price = price
            report.isbn = event.isbn or ""  # isbn is optional

        repo.add(report)




domain.init()


if __name__ == "__main__":
    # The demo runs its handlers inline, so it needs no server.
    domain.config["event_processing"] = "sync"
    with domain.domain_context():
        book_repo = domain.repository_for(Book)

        # Add a book: triggers both the BookAdded event and a fact event
        print("=== Adding a Book ===")
        gatsby = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=Money(amount=12.99),
        )
        gatsby.add_to_catalog()
        book_repo.add(gatsby)

        # Update price: triggers a new fact event with complete state
        print("\n=== Updating Price ===")
        gatsby.update_price(15.99)
        book_repo.add(gatsby)

        # Read fact events from the event store
        fact_stream = f"{Book.meta_.stream_category}-fact-{gatsby.book_id}"
        fact_messages = list(domain.event_store.read_all(fact_stream))
        print(f"\nFact events in stream: {len(fact_messages)}")
        for msg in fact_messages:
            event = msg.to_domain_object()
            print(f"  Title: {event.title}, Price: ${event.price.amount}")

        assert len(fact_messages) == 2  # One per state change
        last_fact = fact_messages[-1].to_domain_object()
        assert last_fact.price.amount == 15.99
        assert last_fact.title == "The Great Gatsby"

        print("\nAll checks passed!")
```

## Next

[Chapter 16: Orchestrating Multi-Step Workflows with Process Managers →](https://docs.proteanhq.com/dev/tutorials/bookshelf/16-process-managers/index.md)
