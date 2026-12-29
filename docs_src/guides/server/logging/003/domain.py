# --8<-- [start:model]
from protean import Aggregate, Command, CommandHandler, Domain

domain = Domain(name="Orders")


class Order(Aggregate):
    customer_id: str
    total: float


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    total: float
    user_tier: str = "standard"
    coupon_code: str | None = None


# --8<-- [end:model]


# --8<-- [start:handler]
from protean import handle
from protean.utils.logging import bind_event_context


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        bind_event_context(
            user_tier=command.user_tier,
            order_total=float(command.total),
            coupon_applied=command.coupon_code is not None,
        )
        # ... handler logic ...


# --8<-- [end:handler]

domain.init()
