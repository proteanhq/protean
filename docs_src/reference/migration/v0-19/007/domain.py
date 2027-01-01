# --8<-- [start:after]
from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Shop")


class Order(Aggregate, stream_category="orders"):
    id: str = auto(identifier=True)
    customer_name: str = field(max_length=50)


class PlaceOrder(Command, part_of=Order):
    customer_name: str = field(max_length=50)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
        return order.id


# --8<-- [end:after]

domain.init()
