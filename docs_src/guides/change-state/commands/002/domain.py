from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import field

domain = Domain(name="Sales")


class Order(Aggregate):
    items: list[str] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    order_id: str
    items: list[str]


class ReserveStock(Command, part_of=Order):
    order_id: str


class ChargeCard(Command, part_of=Order):
    order_id: str


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(id=command.order_id, items=command.items)
        current_domain.repository_for(Order).add(order)
        return order.id


# --8<-- [start:modes]
def process_now(command):
    # Process synchronously (default is based on domain configuration)
    return domain.process(command, asynchronous=False)


def process_later(command):
    # Process asynchronously
    return domain.process(command, asynchronous=True)


# --8<-- [end:modes]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(process_now(PlaceOrder(order_id="ord-1", items=["book"])))  # ord-1
