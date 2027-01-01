# --8<-- [start:elements]
from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain(name="Sales")
domain.config["command_processing"] = "sync"


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list[str] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    items: list[str]


class ReserveStock(Command, part_of=Order):
    order_id: OrderId


class ChargeCard(Command, part_of=Order):
    order_id: OrderId


# --8<-- [end:elements]


# --8<-- [start:place]
def place_order(order_id, items):
    return domain.process(
        PlaceOrder(order_id=order_id, items=items),
        idempotency_key="req-abc-123",
    )


# --8<-- [end:place]


# --8<-- [start:handler]
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        # In a handler, the key is accessible via metadata
        key = command._metadata.headers.idempotency_key

        order = Order(order_id=command.order_id, items=command.items)
        current_domain.repository_for(Order).add(order)
        return key


# --8<-- [end:handler]


# --8<-- [start:place_once]
from protean.exceptions import DuplicateCommandError


def place_order_once(order_id, items):
    try:
        domain.process(
            PlaceOrder(order_id=order_id, items=items),
            idempotency_key="req-abc-123",
            raise_on_duplicate=True,
        )
    except DuplicateCommandError as exc:
        original_result = exc.original_result
        return original_result


# --8<-- [end:place_once]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        print(place_order("ord-42", ["book"]))  # req-abc-123
