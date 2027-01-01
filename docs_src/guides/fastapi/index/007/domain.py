# --8<-- [start:lifespan-imports]
from contextlib import asynccontextmanager

from fastapi import FastAPI

from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)

# --8<-- [end:lifespan-imports]
# isort: split

from protean import Aggregate, Domain
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Ordering")

type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_name: str


# --8<-- [start:lifespan]
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize domain and prepare infrastructure
    domain.init()
    try:
        with domain.domain_context():
            domain.setup_database()
        yield
    finally:
        # Shutdown: release adapter connections, even if the app exits on an error
        domain.close()


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)
register_exception_handlers(app)
# --8<-- [end:lifespan]


@app.post("/orders")
def place_order(payload: dict) -> dict:
    order = Order(customer_name=payload["customer_name"])
    current_domain.repository_for(Order).add(order)
    return {"id": order.order_id}


@app.get("/orders/{order_id}")
def get_order(order_id: str) -> dict:
    order = current_domain.repository_for(Order).get(order_id)
    return {"id": order.order_id, "customer_name": order.customer_name}
