from myapp import domain
from protean import (
    Aggregate,
    Event,
    EventHandler,
    Projection,
    Projector,
    Repository,
    ValueObject,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, Integer, List, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain


class Money(ValueObject):
    amount: Float(required=True)
    currency: String(max_length=3, default="USD")


domain.register(Money)


class OrderItemVO(ValueObject):
    book_id: Identifier(required=True)
    quantity: Integer(min_value=1, required=True)


domain.register(OrderItemVO)


# --8<-- [start:user]
class User(Aggregate):
    name: String(max_length=100, required=True)
    email: String(max_length=254)
    status: String(max_length=20, default="INACTIVE")

    def activate(self):
        if not self.email:
            raise ValidationError({"email": ["email required for activation"]})
        self.status = "ACTIVE"


domain.register(User)


# --8<-- [end:user]


class UserRegistered(Event, part_of=User):
    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


domain.register(UserRegistered)


class UserRepository(Repository, part_of=User):
    def find_by_email(self, email):
        return self.query.filter(email=email).all().first


domain.register(UserRepository)


class Notification(Aggregate):
    recipient: String(max_length=254, required=True)
    kind: String(max_length=50, required=True)


domain.register(Notification)


class WelcomeNotifier(EventHandler, part_of=User):
    @handle(UserRegistered)
    def send_welcome(self, event: UserRegistered):
        current_domain.repository_for(Notification).add(
            Notification(recipient=event.email, kind="welcome")
        )


domain.register(WelcomeNotifier)


class BookAdded(Event, part_of="Book"):
    book_id: Identifier(required=True)
    title: String(required=True)
    price: Float(required=True)


domain.register(BookAdded)


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price = ValueObjectField(Money)

    @classmethod
    def add(cls, title, author, price):
        book = cls(title=title, author=author, price=price)
        book.raise_(BookAdded(book_id=book.id, title=title, price=price.amount))
        return book


domain.register(Book)


class Inventory(Aggregate):
    book_id: Identifier(required=True)
    title: String(max_length=200)
    quantity: Integer(min_value=0, default=0)

    def remove(self, quantity):
        self.quantity -= quantity


domain.register(Inventory)


class InventoryRepository(Repository, part_of=Inventory):
    def find_by_book(self, book_id):
        return self.query.filter(book_id=book_id).all().first


domain.register(InventoryRepository)


class Customer(Aggregate):
    name: String(max_length=100, required=True)
    order_history = List(content_type=Identifier)

    def record_order(self, order_id):
        self.order_history = [*self.order_history, order_id]


domain.register(Customer)


class OrderPlaced(Event, part_of="Order"):
    order_id: Identifier(required=True)
    customer_id: Identifier(required=True)
    items = List(content_type=ValueObjectField(OrderItemVO))


domain.register(OrderPlaced)


class Order(Aggregate):
    customer_id: Identifier(required=True)
    items = List(content_type=ValueObjectField(OrderItemVO))
    total: Float()
    status: String(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_id, items, total=None):
        order = cls(
            customer_id=customer_id, items=items, total=total, status="CONFIRMED"
        )
        order.raise_(
            OrderPlaced(order_id=order.id, customer_id=customer_id, items=items)
        )
        return order


domain.register(Order)


class StockKeeper(EventHandler, part_of=Order):
    """Takes the ordered copies out of stock."""

    @handle(OrderPlaced)
    def remove_ordered_copies(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.find_by_book(item.book_id)
            inventory.remove(item.quantity)
            repo.add(inventory)


domain.register(StockKeeper)


class OrderHistoryRecorder(EventHandler, part_of=Order):
    """Adds each order to the history of the customer who placed it."""

    @handle(OrderPlaced)
    def record(self, event: OrderPlaced):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(event.customer_id)
        customer.record_order(event.order_id)
        repo.add(customer)


domain.register(OrderHistoryRecorder)


class BookCatalog(Projection):
    book_id: Identifier(identifier=True)
    title: String(max_length=200, required=True)
    price: Float()
    copies_sold: Integer(default=0)


domain.register(BookCatalog)


class BookCatalogProjector(
    Projector,
    projector_for=BookCatalog,
    aggregates=[Book, Order],
):
    @handle(BookAdded)
    def add_to_catalog(self, event: BookAdded):
        current_domain.repository_for(BookCatalog).add(
            BookCatalog(book_id=event.book_id, title=event.title, price=event.price)
        )

    @handle(OrderPlaced)
    def count_sold_copies(self, event: OrderPlaced):
        repo = current_domain.repository_for(BookCatalog)
        for item in event.items:
            entry = repo.query.filter(book_id=item.book_id).all().first
            if entry is not None:
                entry.copies_sold += item.quantity
                repo.add(entry)


domain.register(BookCatalogProjector)
