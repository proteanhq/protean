# --8<-- [start:fastapi-import]
from fastapi import FastAPI

# --8<-- [end:fastapi-import]
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto

# --8<-- [start:instrument-import]
from protean.integrations.fastapi import instrument_app

# --8<-- [end:instrument-import]

# The page sets these keys under [telemetry] in domain.toml. The console
# exporter keeps the example from reaching for a collector.
domain = Domain(
    name="Orders",
    config={
        "command_processing": "sync",
        "telemetry": {
            "enabled": True,
            "service_name": "orders-api",
            "exporter": "console",
        },
    },
)


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer: str
    total: float


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId = auto(identifier=True)
    customer: str
    total: float


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> str:
        order = Order(
            order_id=command.order_id,
            customer=command.customer,
            total=command.total,
        )
        domain.repository_for(Order).add(order)
        return order.order_id


# --8<-- [start:instrument]
app = FastAPI()
instrument_app(app, domain)
# --8<-- [end:instrument]


@app.post("/orders", status_code=201)
def place_order(payload: dict) -> dict:
    with domain.domain_context():
        order_id = domain.process(
            PlaceOrder(customer=payload["customer"], total=payload["total"])
        )
    return {"id": order_id}


domain.init()
