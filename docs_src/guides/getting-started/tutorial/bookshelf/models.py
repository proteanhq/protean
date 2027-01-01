# --8<-- [start:models]
from enum import Enum

from bookshelf import domain
from bookshelf.events import (
    BookAdded,
    BookPriceUpdated,
    OrderConfirmed,
    OrderShipped,
)
from bookshelf.identities import BookId, InventoryId, OrderId, OrderItemId
from protean import Aggregate, Entity, Index, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field


class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float


domain.register(Money)


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    state: str | None = field(max_length=50, default=None)
    zip_code: str | None = field(max_length=10, default=None)
    country: str = field(max_length=50, default="US")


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


domain.register(Book)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str = field(max_length=150)
    status: OrderStatus = OrderStatus.PENDING
    items: list["OrderItem"] = field(default_factory=list)

    def add_item(self, book_title: str, quantity: int, unit_price: Money):
        self.items.append(
            OrderItem(book_title=book_title, quantity=quantity, unit_price=unit_price)
        )

    def confirm(self):
        self.status = OrderStatus.CONFIRMED
        self.raise_(
            OrderConfirmed(order_id=self.order_id, customer_name=self.customer_name)
        )

    def ship(self):
        self.status = OrderStatus.SHIPPED
        self.raise_(
            OrderShipped(order_id=self.order_id, customer_name=self.customer_name)
        )

    @invariant.post
    def order_must_have_items(self):
        if not self.items:
            raise ValidationError(
                {"_entity": ["An order must contain at least one item"]}
            )

    @invariant.pre
    def cannot_modify_shipped_order(self):
        if self.status == OrderStatus.SHIPPED:
            raise ValidationError(
                {"_entity": ["Cannot modify an order that has been shipped"]}
            )


domain.register(Order)


class OrderItem(Entity, part_of=Order):
    order_item_id: OrderItemId = auto(identifier=True)
    book_title: str = field(max_length=200)
    quantity: int
    unit_price: Money


domain.register(OrderItem)


class Inventory(Aggregate):
    inventory_id: InventoryId = auto(identifier=True)
    book_id: BookId
    title: str = field(max_length=200)
    quantity: int = 0

    def adjust_stock(self, amount: int):
        self.quantity += amount


domain.register(Inventory)


# --8<-- [end:models]
