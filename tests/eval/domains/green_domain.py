from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    current_domain,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain(name="Store")


class Order(Aggregate):
    customer_name = String(max_length=100, required=True)
    status = String(max_length=20, default="PLACED")

    @classmethod
    def place(cls, customer_name: str) -> "Order":
        return cls(customer_name=customer_name)

    @invariant.post
    def customer_name_is_present(self) -> None:
        if not self.customer_name:
            raise ValidationError({"customer_name": ["Customer name is required"]})


class PlaceOrder(Command, part_of=Order):
    customer_name = String(max_length=100, required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order.place(customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
