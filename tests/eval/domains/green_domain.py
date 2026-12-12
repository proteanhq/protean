from protean import Domain, current_domain, handle, invariant
from protean.exceptions import ValidationError
from protean.fields import String

domain = Domain(name="Store")


@domain.aggregate
class Order:
    customer_name = String(max_length=100, required=True)
    status = String(max_length=20, default="PLACED")

    @classmethod
    def place(cls, customer_name: str) -> "Order":
        return cls(customer_name=customer_name)

    @invariant.post
    def customer_name_is_present(self) -> None:
        if not self.customer_name:
            raise ValidationError({"customer_name": ["Customer name is required"]})


@domain.command(part_of=Order)
class PlaceOrder:
    customer_name = String(max_length=100, required=True)


@domain.command_handler(part_of=Order)
class OrderCommandHandler:
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> None:
        order = Order.place(customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
