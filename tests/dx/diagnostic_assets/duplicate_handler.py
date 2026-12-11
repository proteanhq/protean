from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain(name="Duplicate")


@domain.aggregate
class Order:
    name = String()


@domain.command(part_of=Order)
class PlaceOrder:
    order_id = Identifier()


@domain.command_handler(part_of=Order)
class FirstHandler:
    @handle(PlaceOrder)
    def place(self, command):
        pass


@domain.command_handler(part_of=Order)
class SecondHandler:
    @handle(PlaceOrder)
    def place(self, command):
        pass
