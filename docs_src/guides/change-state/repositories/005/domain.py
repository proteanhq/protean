# --8<-- [start:imports]
from datetime import datetime
from typing import cast

from protean import EventSourcedRepository

# --8<-- [end:imports]
# isort: split
from protean import Aggregate, Domain, Event, apply
from protean.fields import auto

domain = Domain(name="Shop")

type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer: str


class ItemAdded(Event, part_of="Order"):
    order_id: OrderId
    product: str
    quantity: int


class Order(Aggregate, event_sourced=True):
    order_id: OrderId = auto(identifier=True)
    customer: str
    item_count: int = 0

    @classmethod
    def place(cls, order_id: OrderId, customer: str) -> "Order":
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


# --8<-- [start:event_sourced_get_or_none]
def items_or_zero(order_id: str) -> int:
    repo = domain.repository_for(Order)

    # Returns None when the order has no event stream
    order = repo.get_or_none(order_id)
    if order is None:
        return 0
    return order.item_count


def items_at_version(order_id: str, version: int) -> int | None:
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # Returns None when the stream has no event at that version
    order = repo.get_or_none(order_id, at_version=version)
    return None if order is None else order.item_count


def items_as_of(order_id: str, as_of: datetime) -> int | None:
    repo = cast(EventSourcedRepository, domain.repository_for(Order))

    # Returns None when the stream has no events on or before as_of
    order = repo.get_or_none(order_id, as_of=as_of)
    return None if order is None else order.item_count


# --8<-- [end:event_sourced_get_or_none]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Order)
        repo.add(Order.place("order-1", customer="Alice"))

        order = repo.get("order-1")
        order.add_item("pen", quantity=2)
        repo.add(order)

        print(items_or_zero("order-1"))  # 2
        print(items_or_zero("unknown"))  # 0
        print(items_at_version("order-1", 0))  # 0
        print(items_at_version("order-1", 5))  # None
        long_ago = datetime.fromisoformat("2000-01-01T00:00:00+00:00")
        print(items_as_of("order-1", long_ago))  # None
