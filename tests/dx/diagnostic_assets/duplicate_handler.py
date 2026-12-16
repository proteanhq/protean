from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import Identifier, String

domain = Domain(name="Duplicate")


class Order(Aggregate):
    name = String()


class PlaceOrder(Command, part_of=Order):
    order_id = Identifier()


class FirstHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class SecondHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass
