# --8<-- [start:application_service]
from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Entity,
    Event,
    ValueObject,
    current_domain,
    use_case,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain(name="ThinHandlersOrdering")


class Money(ValueObject):
    amount: float
    currency: str = field(max_length=3)


class OrderItem(Entity, part_of="Order"):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: float


type OrderId = str


class OrderPlaced(Event, part_of="Order"):
    order_id: OrderId
    customer_id: str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    items: list[OrderItem] = field(via="order_order_id", default_factory=list)
    total: Money | None = None
    status: str = "draft"

    def add_item(self, product_id: str, quantity: int, unit_price: float) -> None:
        self.items.append(
            OrderItem(product_id=product_id, quantity=quantity, unit_price=unit_price)
        )

    def place(self) -> None:
        if not self.items:
            raise ValidationError({"items": ["Cannot place an order with no items"]})

        self.status = "placed"
        self.raise_(OrderPlaced(order_id=self.order_id, customer_id=self.customer_id))


class OrderApplicationService(ApplicationService, part_of=Order):
    @use_case
    def place_order(self, order_id, customer_id, items, total, currency):
        repo = current_domain.repository_for(Order)
        order = Order(
            order_id=order_id,
            customer_id=customer_id,
            total=Money(amount=total, currency=currency),
        )
        for item in items:
            order.add_item(**item)
        order.place()
        repo.add(order)


# --8<-- [end:application_service]

domain.init()
