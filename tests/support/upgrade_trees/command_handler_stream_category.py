from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Order(Aggregate):
    pass


@domain.command_handler(part_of=Order, stream_category="orders")
class OrderCommandHandler:
    pass
