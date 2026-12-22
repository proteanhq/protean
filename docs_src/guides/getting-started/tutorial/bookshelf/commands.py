# --8<-- [start:commands]
from bookshelf import domain
from bookshelf.models import Book, Order
from protean import Command
from protean.fields import Float, Identifier, Integer, String, Text


# --8<-- [start:add_book]
class AddBook(Command, part_of=Book):
    book_id: Identifier(identifier=True)
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price_amount: Float(required=True)
    description: Text()


# --8<-- [end:add_book]


domain.register(AddBook)


class PlaceOrder(Command, part_of=Order):
    order_id: Identifier(identifier=True)
    customer_name: String(max_length=150, required=True)
    book_title: String(max_length=200, required=True)
    quantity: Integer(required=True)
    unit_price_amount: Float(required=True)


domain.register(PlaceOrder)


class ConfirmOrder(Command, part_of=Order):
    order_id: Identifier(required=True)


domain.register(ConfirmOrder)


class ShipOrder(Command, part_of=Order):
    order_id: Identifier(required=True)


domain.register(ShipOrder)


# --8<-- [end:commands]
