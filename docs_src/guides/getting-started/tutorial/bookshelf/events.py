# --8<-- [start:events]
from bookshelf import domain
from bookshelf.identities import BookId, OrderId
from protean import Event
from protean.fields import field


class BookAdded(Event, part_of="Book"):
    book_id: BookId
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price_amount: float | None = None


domain.register(BookAdded)


class BookPriceUpdated(Event, part_of="Book"):
    book_id: BookId
    new_price: float


domain.register(BookPriceUpdated)


class OrderConfirmed(Event, part_of="Order"):
    order_id: OrderId
    customer_name: str = field(max_length=150)


domain.register(OrderConfirmed)


class OrderShipped(Event, part_of="Order"):
    order_id: OrderId
    customer_name: str = field(max_length=150)


domain.register(OrderShipped)


# --8<-- [end:events]
