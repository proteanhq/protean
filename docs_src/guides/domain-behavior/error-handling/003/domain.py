# ruff: noqa: F811
# The page shows the test as a separate module, so it imports ValidationError again.
from typing import Any

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    Domain,
    Entity,
    current_domain,
    handle,
    invariant,
    use_case,
)
from protean.fields import auto, field

domain = Domain()


# --8<-- [start:order]
from protean.exceptions import InvalidStateError, ValidationError

type OrderId = str


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1, default=1)
    price: float = field(min_value=0.0, default=0.0)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(default_factory=list)
    status: str = "draft"

    @invariant.post
    def must_have_items(self):
        if not self.items:
            raise ValidationError({"_entity": ["Order must contain at least one item"]})

    def place(self):
        if self.status != "draft":
            raise InvalidStateError(f"Cannot place an order that is {self.status}")
        self.status = "placed"


# --8<-- [end:order]


# --8<-- [start:customer]
class Customer(Aggregate):
    email: str = field(max_length=254)


# --8<-- [end:customer]


# --8<-- [start:handler]
class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[dict[str, Any]] = field(default_factory=list)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command):
        # ValidationError if the items are empty
        order = Order.from_dict(
            {"customer_id": command.customer_id, "items": command.items}
        )
        order.place()  # InvalidStateError if invalid transition
        current_domain.repository_for(Order).add(order)


# --8<-- [end:handler]


# --8<-- [start:service]
class OrderService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, customer_id, items):
        order = Order(customer_id=customer_id, items=items)
        order.place()
        current_domain.repository_for(Order).add(order)
        return order.order_id


# --8<-- [end:service]


# --8<-- [start:repository]
from protean.exceptions import InvalidOperationError
from protean.utils.query import Q


def load_order(order_id):
    repo = current_domain.repository_for(Order)

    # Absence is an error: let it raise
    order = repo.get(order_id)  # ObjectNotFoundError → 404
    return order


def register_customer(email):
    repo = current_domain.repository_for(Customer)

    # Absence is expected: check gracefully
    if repo.exists(Q(email=email)):
        raise InvalidOperationError("Email already registered")
    repo.add(Customer(email=email))


# --8<-- [end:repository]


# --8<-- [start:fastapi]
from fastapi import FastAPI

from protean.integrations.fastapi import register_exception_handlers

app = FastAPI()
register_exception_handlers(app)
# --8<-- [end:fastapi]

from protean.integrations.fastapi import DomainContextMiddleware

# Sync processing runs the handler inside the request, so its errors
# reach the exception handlers.
domain.config["command_processing"] = "sync"

app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


# --8<-- [start:endpoint]
@app.post("/orders", status_code=201)
async def place_order(payload: dict):
    # ValidationError → 400, ObjectNotFoundError → 404, etc.
    current_domain.process(PlaceOrder(**payload))
    return {"status": "accepted"}


# --8<-- [end:endpoint]


# --8<-- [start:test]
import pytest

from protean.exceptions import ValidationError


def test_order_requires_items():
    with pytest.raises(ValidationError) as exc:
        Order(customer_id="c1", items=[])
    assert "must contain at least one item" in str(exc.value)


# --8<-- [end:test]

domain.init()
