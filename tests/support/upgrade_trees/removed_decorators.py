from protean import Domain, current_domain, handle
from protean.core.command_handler import BaseCommandHandler
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate(stream_category="orders")
class Order:
    customer_name = String(max_length=50, required=True)


@domain.command(part_of=Order)
class PlaceOrder:
    customer_name = String(max_length=50, required=True)


class OrderCommandHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
        return order.id


domain.register(OrderCommandHandler, part_of=Order)
