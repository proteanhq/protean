# --8<-- [start:full]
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
from protean.fields import Float, Identifier, String, Text
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain

domain = Domain()


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)


class BookAdded(Event, part_of="Book"):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price_amount: Float()


class BookPriceUpdated(Event, part_of="Book"):
    book_id: Identifier(required=True)
    new_price: Float(required=True)


# --8<-- [start:aggregate]
class Book(
    Aggregate,
    fact_events=True,
    indexes=[
        Index("author"),
        Index("isbn", unique=True),
    ],
):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)
    description: Text()

    def add_to_catalog(self):
        self.raise_(
            BookAdded(
                book_id=self.id,
                title=self.title,
                author=self.author,
                price_amount=self.price.amount if self.price else 0,
            )
        )

    def update_price(self, new_price: float):
        self.price = Money(amount=new_price)
        self.raise_(BookPriceUpdated(book_id=self.id, new_price=new_price))


# --8<-- [end:aggregate]


# --8<-- [start:projection]
class BookReport(Projection):
    """Marketing dashboard projection: populated from fact events.

    When running with ``protean server`` (async processing), the
    ``BookReportHandler`` below maintains this projection automatically.
    """

    book_id: Identifier(identifier=True, required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price: Float()
    isbn: String(max_length=13)


# --8<-- [end:projection]


# --8<-- [start:handler]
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

        report = repo.get_or_none(event.id)
        if report is None:
            report = BookReport(
                book_id=event.id,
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


# --8<-- [end:handler]


domain.init()


# --8<-- [start:usage]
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
        fact_stream = f"{Book.meta_.stream_category}-fact-{gatsby.id}"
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
# --8<-- [end:usage]
# --8<-- [end:full]
