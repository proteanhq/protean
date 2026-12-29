from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import field

domain = Domain(name="Duplicate")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class PlaceOrder(Command, part_of=Order):
    order_id: str | None = None


class FirstHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass


class SecondHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command):
        pass
