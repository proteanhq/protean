# --8<-- [start:model]
from fastapi import FastAPI

from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Entity,
    current_domain,
    use_case,
)
from protean.fields import auto, field
from protean.integrations.fastapi import DomainContextMiddleware

domain = Domain(name="Shop")


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1, default=1)


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    status: str = "draft"
    total: float | None = None
    items: list[OrderItem] = field(default_factory=list)

    def add_item(self, product_id, quantity=1):
        self.items.append(OrderItem(product_id=product_id, quantity=quantity))

    def place(self):
        self.status = "placed"


# --8<-- [end:model]


# --8<-- [start:service]
class OrderService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id, items, total):
        order = Order(customer_id=customer_id, total=total)
        for item in items:
            order.add_item(**item)
        order.place()
        current_domain.repository_for(Order).add(order)
        return order


# --8<-- [end:service]


# --8<-- [start:endpoint]
app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


@app.post("/orders")
async def create_order(payload: dict):
    service = OrderService()
    order = service.place_order(**payload)
    return {"id": order.order_id}


# --8<-- [end:endpoint]

domain.init()
