# --8<-- [start:domain]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    handle,
)
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="ecommerce")


type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    product_id: str
    quantity: int = 1
    status: str = "draft"
    total: float = 0.0

    def place(self):
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.order_id,
                customer_id=self.customer_id,
                product_id=self.product_id,
                quantity=self.quantity,
                total=self.total,
            )
        )


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    customer_id: str
    product_id: str
    quantity: int
    total: float


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    customer_id: str
    product_id: str
    quantity: int = 1
    total: float


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        repo = current_domain.repository_for(Order)
        order = Order(
            order_id=command.order_id,
            customer_id=command.customer_id,
            product_id=command.product_id,
            quantity=command.quantity,
            total=command.total,
        )
        order.place()
        repo.add(order)


class Inventory(Aggregate):
    product_id: str = auto(identifier=True)
    available_quantity: int = 0
    reserved_quantity: int = 0

    def reserve(self, order_id, quantity):
        self.available_quantity -= quantity
        self.reserved_quantity += quantity
        self.raise_(
            InventoryReserved(
                product_id=self.product_id, order_id=order_id, quantity=quantity
            )
        )


class InventoryReserved(Event, part_of=Inventory):
    product_id: str
    order_id: OrderId
    quantity: int


class InventoryEventHandler(
    EventHandler,
    part_of=Inventory,
    stream_category="ecommerce::order",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(Inventory)
        inventory = repo.get(event.product_id)
        inventory.reserve(order_id=event.order_id, quantity=event.quantity)
        repo.add(inventory)


class OrderDashboard(Projection):
    order_id: OrderId = auto(identifier=True)
    customer_id: str | None = None
    status: str | None = None
    total: float | None = None


class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced):
        repo = current_domain.repository_for(OrderDashboard)
        repo.add(
            OrderDashboard(
                order_id=event.order_id,
                customer_id=event.customer_id,
                status="placed",
                total=event.total,
            )
        )


# --8<-- [end:domain]

domain.init()
