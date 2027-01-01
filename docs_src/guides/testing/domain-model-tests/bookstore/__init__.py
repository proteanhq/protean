# --8<-- [start:domain]
from protean import (
    Aggregate,
    Domain,
    DomainService,
    Entity,
    Event,
    ValueObject,
    atomic_change,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="Bookstore")

type BookId = str


class BookPublished(Event, part_of="Book"):
    book_id: BookId


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=100)
    body: str | None = None
    status: str = field(max_length=20, default="DRAFT")

    def publish(self):
        self.status = "PUBLISHED"
        self.raise_(BookPublished(book_id=self.book_id))


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")

    def add(self, other):
        if other.currency != self.currency:
            raise ValidationError({"currency": ["Cannot add different currencies"]})
        return Money(
            amount=round(self.amount + other.amount, 2), currency=self.currency
        )


class OrderItem(Entity, part_of="Order"):
    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)
    price: float = 0.0
    subtotal: float = 0.0


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    total_amount: float = 0.0
    status: str = field(max_length=20, default="PENDING")
    items: list[OrderItem] = field(default_factory=list)

    @invariant.post
    def total_should_be_sum_of_item_prices(self):
        if self.total_amount != sum(i.subtotal for i in self.items):
            raise ValidationError({"_entity": ["Total should be sum of item prices"]})

    @invariant.pre
    def shipped_orders_cannot_change(self):
        if self.status == "SHIPPED":
            raise ValidationError({"_entity": ["A shipped order cannot be changed"]})

    def add_item(self, product_id, quantity, price):
        with atomic_change(self):
            self.items.append(
                OrderItem(
                    product_id=product_id,
                    quantity=quantity,
                    price=price,
                    subtotal=quantity * price,
                )
            )
            self.total_amount = sum(i.subtotal for i in self.items)

    def cancel_item(self, product_id):
        item = next(i for i in self.items if i.product_id == product_id)
        with atomic_change(self):
            self.items.remove(item)
            self.total_amount = sum(i.subtotal for i in self.items)


class Inventory(Aggregate):
    product_id: str = field(max_length=50)
    title: str = field(max_length=200)
    quantity: int = 0


class OrderFulfillmentService(DomainService, part_of=[Order, Inventory]):
    def __init__(self, order, inventories):
        super().__init__(order, *inventories)
        self.order = order
        self.inventories = {inv.product_id: inv for inv in inventories}

    @invariant.pre
    def every_item_should_be_in_stock(self):
        for item in self.order.items:
            stock = self.inventories.get(item.product_id)
            if stock is None or stock.quantity < item.quantity:
                raise ValidationError(
                    {"_service": [f"Insufficient stock for {item.product_id}"]}
                )

    def confirm_order(self):
        self.order.status = "CONFIRMED"


# --8<-- [end:domain]
