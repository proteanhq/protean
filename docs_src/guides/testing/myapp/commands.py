from myapp import domain
from myapp.models import (
    Book,
    Inventory,
    Money,
    Order,
    OrderItemVO,
    User,
    UserRegistered,
)
from protean import Command, CommandHandler, handle
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, List, String
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain


class Register(Command, part_of=User):
    user_id: Identifier(identifier=True)
    email: String(max_length=254, required=True)
    name: String(max_length=100, required=True)


domain.register(Register)


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register):
        repo = current_domain.repository_for(User)
        if repo.find_by_email(command.email) is not None:
            raise ValidationError({"email": ["already registered"]})

        user = User(id=command.user_id, email=command.email, name=command.name)
        user.raise_(UserRegistered(user_id=user.id, email=user.email, name=user.name))
        repo.add(user)


domain.register(UserCommandHandler)


class AddBook(Command, part_of=Book):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    price_amount: Float(required=True)


domain.register(AddBook)


class PlaceOrder(Command, part_of=Order):
    customer_id: Identifier(required=True)
    items = List(content_type=ValueObjectField(OrderItemVO))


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
        return book.id


domain.register(BookCommandHandler)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        inventory_repo = current_domain.repository_for(Inventory)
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
