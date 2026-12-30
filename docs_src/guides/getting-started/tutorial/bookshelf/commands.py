# --8<-- [start:commands]
from bookshelf import domain
from bookshelf.identities import BookId, OrderId
from bookshelf.models import Book, Order
from protean import Command
from protean.fields import auto, field


# --8<-- [start:add_book]
class AddBook(Command, part_of=Book):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price_amount: float
    description: str | None = None


# --8<-- [end:add_book]


domain.register(AddBook)


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price_amount: float


domain.register(PlaceOrder)


class ConfirmOrder(Command, part_of=Order):
    order_id: OrderId


domain.register(ConfirmOrder)


class ShipOrder(Command, part_of=Order):
    order_id: OrderId


domain.register(ShipOrder)


# --8<-- [end:commands]
