# --8<-- [start:events]
from bookshelf import domain
from protean import Event
from protean.fields import Float, Identifier, String


class BookAdded(Event, part_of="Book"):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price_amount: Float()


domain.register(BookAdded)


class BookPriceUpdated(Event, part_of="Book"):
    book_id: Identifier(required=True)
    new_price: Float(required=True)


domain.register(BookPriceUpdated)


class OrderConfirmed(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: String(max_length=150, required=True)


domain.register(OrderConfirmed)


class OrderShipped(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_name: String(max_length=150, required=True)


domain.register(OrderShipped)


# --8<-- [end:events]
