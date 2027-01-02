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
from protean.fields import auto, field
from protean.utils.globals import current_domain

type BookId = str
type CustomerId = str
type OrderId = str


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3, default="USD")


domain.register(Money)


class OrderItemVO(ValueObject):
    book_id: BookId
    quantity: int = field(min_value=1)


domain.register(OrderItemVO)


# --8<-- [start:user]
type UserId = str


class User(Aggregate):
    user_id: UserId = auto(identifier=True)
    name: str = field(max_length=100)
    email: str | None = field(max_length=254, default=None)
    status: str = field(max_length=20, default="INACTIVE")

    def activate(self):
        if not self.email:
            raise ValidationError({"email": ["email required for activation"]})
        self.status = "ACTIVE"


domain.register(User)


# --8<-- [end:user]


class UserRegistered(Event, part_of=User):
    user_id: UserId
    email: str
    name: str


domain.register(UserRegistered)


class UserRepository(Repository, part_of=User):
    def find_by_email(self, email):
        return self.query.filter(email=email).all().first


domain.register(UserRepository)


class Notification(Aggregate):
    recipient: str = field(max_length=254)
    kind: str = field(max_length=50)


domain.register(Notification)


class WelcomeNotifier(EventHandler, part_of=User):
    @handle(UserRegistered)
    def send_welcome(self, event: UserRegistered):
        current_domain.repository_for(Notification).add(
            Notification(recipient=event.email, kind="welcome")
        )


domain.register(WelcomeNotifier)


class BookAdded(Event, part_of="Book"):
    book_id: BookId
    title: str
    price: float


domain.register(BookAdded)


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price: Money | None = None

    @classmethod
    def add(cls, title, author, price):
        book = cls(title=title, author=author, price=price)
        book.raise_(BookAdded(book_id=book.book_id, title=title, price=price.amount))
        return book


domain.register(Book)


class Inventory(Aggregate):
    book_id: BookId
    title: str | None = field(max_length=200, default=None)
    quantity: int = field(min_value=0, default=0)

    def remove(self, quantity):
        self.quantity -= quantity


domain.register(Inventory)


class InventoryRepository(Repository, part_of=Inventory):
    def find_by_book(self, book_id):
        return self.query.filter(book_id=book_id).all().first


domain.register(InventoryRepository)


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str = field(max_length=100)
    order_history: list[OrderId] = field(default_factory=list)

    def record_order(self, order_id):
        self.order_history = [*self.order_history, order_id]


domain.register(Customer)


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: CustomerId
    items: list[OrderItemVO] = field(default_factory=list)


domain.register(OrderPlaced)


# --8<-- [start:order]
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: CustomerId
    items: list[OrderItemVO] = field(default_factory=list)
    total: float | None = None
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_id, items, total=None):
        order = cls(
            customer_id=customer_id, items=items, total=total, status="CONFIRMED"
        )
        order.raise_(
            OrderPlaced(order_id=order.order_id, customer_id=customer_id, items=items)
        )
        return order


# --8<-- [end:order]


domain.register(Order)


class StockKeeper(EventHandler, part_of=Order):
    """Takes the ordered copies out of stock."""

    @handle(OrderPlaced)
    def remove_ordered_copies(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        for item in event.items:
            inventory = repo.find_by(book_id=item.book_id)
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
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    price: float | None = None
    copies_sold: int = 0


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
