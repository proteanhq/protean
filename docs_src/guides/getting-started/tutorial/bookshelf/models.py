# --8<-- [start:models]
from enum import Enum

from bookshelf import domain
from bookshelf.events import (
    BookAdded,
    BookPriceUpdated,
    OrderConfirmed,
    OrderShipped,
)
from protean import Aggregate, Entity, Index, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Float, HasMany, Identifier, Integer, String, Text
from protean.fields import ValueObject as ValueObjectField


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)


domain.register(Money)


class Address(ValueObject):
    street: String(max_length=200)
    city: String(max_length=100)
    state: String(max_length=50)
    zip_code: String(max_length=10)
    country: String(max_length=50, default="US")


domain.register(Address)


class OrderStatus(Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"


class Book(
    Aggregate,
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


domain.register(Book)


class Order(Aggregate):
    customer_name: String(max_length=150, required=True)
    status: String(
        max_length=20, choices=OrderStatus, default=OrderStatus.PENDING.value
    )
    items = HasMany("OrderItem")

    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        self.add_items(
            OrderItem(book_title=book_title, quantity=quantity, unit_price=unit_price)
        )

    def confirm(self):
        self.status = OrderStatus.CONFIRMED.value
        self.raise_(OrderConfirmed(order_id=self.id, customer_name=self.customer_name))

    def ship(self):
        self.status = OrderStatus.SHIPPED.value
        self.raise_(OrderShipped(order_id=self.id, customer_name=self.customer_name))

    @invariant.post
    def order_must_have_items(self):
        if not self.items:
            raise ValidationError(
                {"_entity": ["An order must contain at least one item"]}
            )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED.value:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )


domain.register(Order)


class OrderItem(Entity, part_of=Order):
    book_title: String(max_length=200, required=True)
    quantity: Integer(required=True)
    unit_price = ValueObjectField(Money)


domain.register(OrderItem)


class Inventory(Aggregate):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)
    quantity: Integer(default=0)

    def adjust_stock(self, amount: int):
        self.quantity += amount


domain.register(Inventory)


# --8<-- [end:models]
