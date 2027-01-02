from protean import Aggregate, Domain, Event, apply
from protean.fields import auto

domain = Domain(name="Shop")


class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer: str


class ItemAdded(Event, part_of="Order"):
    order_id: str
    product: str
    quantity: int


class Order(Aggregate, event_sourced=True):
    order_id: str = auto(identifier=True)
    customer: str
    item_count: int = 0

    @classmethod
    def place(cls, order_id: str, customer: str) -> "Order":
        order = cls(order_id=order_id, customer=customer)
        order.raise_(OrderPlaced(order_id=order_id, customer=customer))
        return order

    def add_item(self, product: str, quantity: int) -> None:
        self.raise_(
            ItemAdded(order_id=self.order_id, product=product, quantity=quantity)
        )

    @apply
    def placed(self, event: OrderPlaced) -> None:
        self.order_id = event.order_id
        self.customer = event.customer
        self.item_count = 0

    @apply
    def item_added(self, event: ItemAdded) -> None:
        self.item_count += event.quantity


# --8<-- [start:service]
from datetime import datetime
from typing import cast

from protean import (
    ApplicationService,
    EventSourcedRepository,
    current_domain,
    use_case,
)
from protean.utils.reflection import declared_fields


class OrderHistoryService(ApplicationService, part_of=Order):
    @use_case
    def at_version(self, order_id: str, version: int) -> Order:
        """Return the order as it was at ``version``."""
        repo = cast(EventSourcedRepository, current_domain.repository_for(Order))
        return repo.get(order_id, at_version=version)

    @use_case
    def as_of(self, order_id: str, timestamp: datetime) -> Order:
        """Return the order as it was at ``timestamp``."""
        repo = cast(EventSourcedRepository, current_domain.repository_for(Order))
        return repo.get(order_id, as_of=timestamp)

    @use_case
    def compare(self, order_id: str, version_a: int, version_b: int) -> dict:
        """Return the fields that differ between two versions of the order."""
        repo = cast(EventSourcedRepository, current_domain.repository_for(Order))
        before = repo.get(order_id, at_version=version_a)
        after = repo.get(order_id, at_version=version_b)

        return {
            name: {"before": getattr(before, name), "after": getattr(after, name)}
            for name in declared_fields(before)
            if getattr(before, name) != getattr(after, name)
        }


# --8<-- [end:service]


# --8<-- [start:api]
from datetime import UTC

from fastapi import FastAPI, HTTPException
from pydantic import AwareDatetime

from protean.exceptions import ObjectNotFoundError
from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


def order_state(order: Order) -> dict:
    return {
        "order_id": order.order_id,
        "customer": order.customer,
        "item_count": order.item_count,
        "version": order._version,
    }


@app.get("/orders/{order_id}/at-version/{version}")
async def order_at_version(order_id: str, version: int):
    try:
        order = OrderHistoryService().at_version(order_id, version)
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return order_state(order)


@app.get("/orders/{order_id}/as-of")
async def order_as_of(order_id: str, timestamp: AwareDatetime):
    try:
        order = OrderHistoryService().as_of(order_id, timestamp.astimezone(UTC))
    except ObjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return order_state(order)


# --8<-- [end:api]

domain.init()
