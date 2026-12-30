# --8<-- [start:place_order]
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="Orders")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[str] = field(default_factory=list)
    total: float | None = None


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = field(identifier=True)
    items: list[str] = field(default_factory=list)
    total: float | None = None


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        repo = current_domain.repository_for(Order)

        # If the order already exists, this command was already handled.
        # `repo.get` raises ObjectNotFoundError when there is no such order.
        try:
            repo.get(command.order_id)
            return command.order_id
        except ObjectNotFoundError:
            pass

        order = Order(
            order_id=command.order_id,
            items=command.items,
            total=command.total,
        )
        repo.add(order)
        return order.order_id


# --8<-- [end:place_order]

domain.init()
