from typing import cast

from myapp import domain
from myapp.models import (
    Book,
    CustomerId,
    Inventory,
    InventoryRepository,
    Money,
    Order,
    OrderItemVO,
    User,
    UserId,
    UserRegistered,
    UserRepository,
)
from protean import Command, CommandHandler, handle
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.globals import current_domain


class Register(Command, part_of=User):
    user_id: UserId = field(identifier=True)
    email: str = field(max_length=254)
    name: str = field(max_length=100)


domain.register(Register)


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register):
        repo = cast(UserRepository, current_domain.repository_for(User))
        if repo.find_by_email(command.email) is not None:
            raise ValidationError({"email": ["already registered"]})

        user = User(user_id=command.user_id, email=command.email, name=command.name)
        user.raise_(
            UserRegistered(user_id=user.user_id, email=command.email, name=command.name)
        )
        repo.add(user)


domain.register(UserCommandHandler)


class AddBook(Command, part_of=Book):
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    price_amount: float


domain.register(AddBook)


class PlaceOrder(Command, part_of=Order):
    customer_id: CustomerId
    items: list[OrderItemVO] = field(default_factory=list)


domain.register(PlaceOrder)


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook):
        book = Book.add(
            title=command.title,
            author=command.author,
            price=Money(amount=command.price_amount),
        )
        current_domain.repository_for(Book).add(book)
        return book.book_id


domain.register(BookCommandHandler)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        inventory_repo = cast(
            InventoryRepository, current_domain.repository_for(Inventory)
        )
        for item in command.items:
            inventory = inventory_repo.find_by_book(item.book_id)
            if inventory is None:
                raise ValidationError({"items": [f"Unknown book: {item.book_id}"]})
            if inventory.quantity < item.quantity:
                raise ValidationError({"items": ["Insufficient stock"]})

        book_repo = current_domain.repository_for(Book)
        total = sum(
            book_repo.get(item.book_id).price.amount * item.quantity
            for item in command.items
        )

        order = Order.place(
            customer_id=command.customer_id, items=command.items, total=total
        )
        current_domain.repository_for(Order).add(order)


domain.register(OrderCommandHandler)
