# --8<-- [start:imports]
from typing import Any

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

from protean import Aggregate, Command, CommandHandler, current_domain
from protean.integrations.fastapi import DomainContextMiddleware

# --8<-- [end:imports]
# isort: split
from protean import Domain, handle
from protean.fields import field

domain = Domain(name="Shipping")


class Order(Aggregate):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder) -> None:
        domain.repository_for(Order).add(
            Order(customer_id=command.customer_id, items=command.items)
        )


domain.init()


# --8<-- [start:middleware]
app = FastAPI()
router = APIRouter()


class PlaceOrderRequest(BaseModel):
    customer_id: str
    items: list[dict]


app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/orders": domain},
)


@router.post("/orders")
async def place_order(request: PlaceOrderRequest):
    # No need to extract headers: the middleware already did it.
    # The correlation ID flows through automatically.
    current_domain.process(PlaceOrder(**request.model_dump()))


app.include_router(router)
# --8<-- [end:middleware]
