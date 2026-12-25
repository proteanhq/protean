"""Chapter 17: the ``BookReportHandler`` from Chapter 15, storing ISBNs in upper case."""

from protean import (
    Aggregate,
    Domain,
    EventHandler,
    Projection,
    ValueObject,
    handle,
)
from protean.fields import Float, Identifier, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain

domain = Domain(name="bookshelf")
domain.config["event_processing"] = "sync"


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)


class Book(Aggregate, fact_events=True):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)


class BookReport(Projection):
    book_id: Identifier(identifier=True, required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price: Float()
    isbn: String(max_length=13)


# --8<-- [start:handler]
class BookReportHandler(EventHandler, part_of=Book):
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
                isbn=(event.isbn or "").upper(),  # isbn is optional
            )
        else:
            report.title = event.title
            report.author = event.author
            report.price = price
            report.isbn = (event.isbn or "").upper()  # isbn is optional

        repo.add(report)


# --8<-- [end:handler]


domain.init()
