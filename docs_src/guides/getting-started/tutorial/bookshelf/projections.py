# --8<-- [start:projections]
from bookshelf import domain
from bookshelf.events import BookAdded, BookPriceUpdated
from bookshelf.identities import BookId
from bookshelf.models import Book
from protean import Projection, Projector
from protean.core.projector import on
from protean.fields import auto, field
from protean.utils.globals import current_domain


class BookCatalog(Projection):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price: float | None = None
    isbn: str | None = field(max_length=13, default=None)


domain.register(BookCatalog)


class BookCatalogProjector(Projector, projector_for=BookCatalog, aggregates=[Book]):
    @on(BookAdded)
    def on_book_added(self, event: BookAdded):
        catalog_entry = BookCatalog(
            book_id=event.book_id,
            title=event.title,
            author=event.author,
            price=event.price_amount,
            isbn=getattr(event, "isbn", ""),
        )
        current_domain.repository_for(BookCatalog).add(catalog_entry)

    @on(BookPriceUpdated)
    def on_price_updated(self, event: BookPriceUpdated):
        repo = current_domain.repository_for(BookCatalog)
        entry = repo.get(event.book_id)
        entry.price = event.new_price
        repo.add(entry)


domain.register(BookCatalogProjector)


# --8<-- [end:projections]
